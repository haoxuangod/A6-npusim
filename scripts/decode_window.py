"""Bounded offline SDK worker. Invoked by run_result in isolated Python."""
import hashlib
import json
import math
from pathlib import Path
import resource
import struct
import sys
import types


def require(ok, message):
    if not ok:
        raise ValueError(message)


CHUNK_BYTES = 32 << 20


def entries(sdk, path, layout, cores, rejects, size):
    fmt, explicit = sdk.LAYOUTS[layout]
    record = struct.Struct(fmt)
    block = CHUNK_BYTES // record.size * record.size
    require(block and size and not size % record.size, '记录截断')
    index = 0
    with path.open('rb') as stream:
        for offset in range(0, size, block):
            length = min(block, size - offset)
            data = stream.read(length)
            require(len(data) == length, '记录截断')
            for fields in record.iter_unpack(data):
                tick, core, sub, pc = fields[:4]
                popped = fields[4] if explicit else int(core >= cores)
                require(core < cores * (1 if explicit else 2) and popped in (0, 1), '核编号越界')
                raw = sdk.RawEntry(index=index, time=tick, core=core % cores, sub=sub, pc=pc,
                                   is_popped=popped, dec=sdk.decode_c_string(fields[-2]),
                                   exe=sdk.decode_c_string(fields[-1]))
                index += 1
                item, why = sdk.parse_entry(raw)
                if item is None:
                    rejects[why or 'unknown'] += 1
                else:
                    yield item
            del data
        require(not stream.read(1), '记录长度变化')


class Window:
    """Append-only SDK output; two actual rows suffice for KernelInfo time fields."""
    def __init__(self, db, sdk):
        self.sdk = sdk
        self.batch = []
        self.count = 0
        self.first = self.last = None
        self.db = db
        # Preserve the SDK primary key across blocks without retaining strings.
        db.execute('CREATE TABLE ticks(id INTEGER PRIMARY KEY, lo INTEGER, hi INTEGER)')

    def append(self, row):
        require(0 <= row.tick_start <= row.tick_end < 1 << 63, 'SDK ticks 越界')
        self.batch.append(row)
        if len(self.batch) >= 2048:
            self.flush()
        self.count += 1
        if self.first is None or row.tick_start < self.first.tick_start:
            self.first = row
        if self.last is None or row.tick_end > self.last.tick_end:
            self.last = row

    def flush(self):
        if not self.batch:
            return
        # Bind every SDK column, including source_pc and derived parameters.
        # Only validated IDs and ticks survive the batch (global uniqueness).
        self.sdk._insert_rows(self.db, self.batch)
        self.db.execute('INSERT INTO ticks SELECT ExecInstrId, ExecInstrTickStart, '
                        'ExecInstrTickEnd FROM ExecutedInstructions')
        self.db.execute('DELETE FROM ExecutedInstructions')
        self.batch.clear()


def decode_window(decoder, path, cores, arch):
    from collections import Counter
    from contextlib import closing, redirect_stdout
    import sqlite3

    source = decoder.read_bytes()
    sdk = types.ModuleType('offline_instr_decoder')
    sys.modules[sdk.__name__] = sdk
    sdk.__file__ = str(decoder)
    # Adapt only the output container in this private module. Run the SDK's
    # pairing loop once, including both pending maps and zero-duration filters.
    init = b'    rows: List[ExpectedRow] = []'
    require(source.count(init) == 1, 'SDK rows 接口不兼容')
    adapted = source.replace(init, b'    rows = _window')
    exec(compile(adapted, str(decoder), 'exec'), sdk.__dict__)
    size = path.stat().st_size
    try:
        with redirect_stdout(None):
            layout = sdk.probe_layout(path)
    except (RuntimeError, struct.error):
        return dict(reason='instr.bin 布局无效、歧义或记录截断')
    records = size // struct.calcsize(sdk.LAYOUTS[layout][0])
    rejects = Counter()
    with closing(sqlite3.connect(':memory:')) as db:
        sdk._create_sim_db(db)
        sdk._window = Window(db, sdk)
        rows, pairing = sdk.simulate_helper_rows(entries(sdk, path, layout, cores, rejects, size))
        require(rows is sdk._window, 'SDK rows 接口不兼容')
        rows.flush()
        stats = dict(layout=layout, max_cores=cores, records=records, matched=rows.count,
                     pairing=dict(pairing), reject=dict(rejects),
                     decoder_sha256=hashlib.sha256(source).hexdigest(),
                     adapter_sha256=hashlib.sha256(adapted).hexdigest())
        if not rows.count or rows.first.tick_start == rows.last.tick_end:
            return dict(stats, reason='instr.bin 无正跨度配对区间')
        start, end = rows.first.tick_start, rows.last.tick_end
        totals = db.execute('SELECT count(*), min(lo), max(hi) FROM ticks').fetchone()
        require(totals == (rows.count, start, end), 'SDK 配对行冲突')
        sdk._insert_kernel_info(db, [rows.first, rows.last], arch, 'kernel')
        info = dict(db.execute('SELECT KernelInfoAttr, KernelInfoVal FROM KernelInfo'))
    require(str(end - start) == str(info['exec_time_ticks']), 'SDK ticks 冲突')
    freq = float(info['frequency_ghz'])
    ns = float(info['exec_time_ns'])
    if (info['arch'] == arch and sdk.FREQUENCY_GHZ_BY_ARCH.get(arch) == freq
            and math.isfinite(freq) and freq > 0 and math.isfinite(ns)
            and math.isclose(ns, (end-start)/freq, rel_tol=1e-10)):
        stats['sdk_estimate'] = dict(arch=arch, cycles=end-start, frequency_ghz=freq,
                                     estimated_us=ns/1000, measured=False,
                                     scope='matched_instruction_window')
    else:
        stats['sdk_estimate_reason'] = 'SDK 架构、频率或 ns 单位未核实'
    return dict(stats, status='PARTIAL', scope='matched_instruction_window',
                start_tick=start, end_tick=end, ticks=end-start,
                reason='仅整段匹配窗口，缺独立 kernel 边界、实际频率与 tick 时钟域证明')


if __name__ == '__main__':
    resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (120, 120))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    _, decoder, trace, cores, arch = sys.argv
    print(json.dumps(decode_window(Path(decoder), Path(trace), int(cores), arch), allow_nan=False))
