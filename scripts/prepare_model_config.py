"""Copy one verified sysconf JSON contract; not a model schema or launcher."""
import argparse
import hashlib
import json
from pathlib import Path
import sys


def positive_integer(value):
    if type(value) is not int or value < 1:
        raise ValueError('threads must be a positive JSON integer (not bool/float/string)')
    return value


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key: ' + key)
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError('non-JSON constant: ' + value)


class JsonNumber(str):
    """A number token validated by json.loads, never a user JSON string."""


def encode_config(value):
    """Keep number tokens exact; delegate string escaping to the JSON encoder."""
    if isinstance(value, JsonNumber):
        return str(value)
    if isinstance(value, dict):
        return '{' + ', '.join(json.dumps(key, ensure_ascii=False) + ': ' + encode_config(item)
                               for key, item in value.items()) + '}'
    if isinstance(value, list):
        return '[' + ', '.join(encode_config(item) for item in value) + ']'
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def prepare(source, output_dir, threads, origin, reason, requested_threads=None,
            confirmed_change=False):
    if origin not in ('default', 'explicit', 'file') or not reason.strip():
        raise ValueError('origin and nonempty decision reason are required')
    source = Path(source).resolve(strict=True)
    raw = source.read_bytes()
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_object,
                      parse_int=JsonNumber, parse_float=JsonNumber, parse_constant=reject_constant)
    if (not isinstance(data, dict) or not isinstance(data.get('sysconf'), dict)
            or 'esl_top_thread_cnt' not in data['sysconf']):
        raise ValueError('unsupported format: verify current consumer before conversion')
    original = data['sysconf']['esl_top_thread_cnt']
    if isinstance(original, JsonNumber) and original.isdecimal():
        original = int(original)
    original = positive_integer(original)
    selected = original if threads is None else positive_integer(threads)
    if requested_threads is not None:
        positive_integer(requested_threads)
    if origin == 'default' and requested_threads is not None:
        raise ValueError('automatic selection is not explicit user intent')
    if origin == 'explicit' and requested_threads is None:
        raise ValueError('explicit origin requires requested_threads')
    requested = original if origin == 'file' and requested_threads is None else requested_threads
    if not confirmed_change and ((origin == 'file' and selected != original)
                                 or (requested is not None and selected != requested)
                                 or (origin == 'file' and requested != original)):
        raise ValueError('user confirmation required before changing explicit input')
    data['sysconf']['esl_top_thread_cnt'] = selected
    encoded = (encode_config(data) + '\n').encode('utf-8')
    directory = Path(output_dir).resolve()
    # A fresh directory prevents overwriting a user file or a prior attempt.
    directory.mkdir(parents=False, exist_ok=False)
    target = directory / 'model.json'
    receipt = dict(origin=origin, source_path=str(source),
                   source_sha256=hashlib.sha256(raw).hexdigest(), source_threads=original,
                   requested_threads=requested, final_threads=selected,
                   confirmed_change=bool(confirmed_change), reason=reason,
                   config_path=str(target), config_sha256=hashlib.sha256(encoded).hexdigest(),
                   effective_verified=False)
    target.write_bytes(encoded)
    (directory / 'configuration.json').write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True, help='new directory; parent must exist')
    parser.add_argument('--threads', type=int)
    parser.add_argument('--origin', choices=('default', 'explicit', 'file'), required=True)
    parser.add_argument('--requested-threads', type=int)
    parser.add_argument('--reason', required=True)
    parser.add_argument('--confirmed-change', action='store_true', help='only after recorded user choice')
    try:
        result = prepare(**vars(parser.parse_args()))
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
