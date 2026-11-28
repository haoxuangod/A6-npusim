"""Original FA forward/backward kernels with the previous case-3 data subset."""
from pathlib import Path
import sys

import torch
from support import compare, execute

BASE = Path(__file__).resolve().parent


def run(checks, tensors):
    # Import only after execute() installs the NPUUtils adapter: this source
    # queries the NPU properties at module import time.
    sys.path.insert(0, str(BASE / 'sources'))
    import fa_all

    def load(name):
        value = torch.load(BASE / 'data/fa_case3' / (name + '.pt'),
                           map_location='cpu', weights_only=True)
        assert value.shape == (64, 4, 32) and value.dtype == torch.bfloat16
        return value

    q, k, v = [load(name).npu().detach().requires_grad_() for name in ('q', 'k', 'v')]
    q_args = torch.zeros(64, dtype=torch.int32)
    k_args = torch.zeros(64, dtype=torch.int32)
    mask = fa_all.generate_mask_fn_vectorized([32, 32], [32, 32], 2, 32, 32, q_args, k_args)
    cu_q = torch.tensor([0, 32, 64], dtype=torch.int32).npu()
    cu_k = torch.tensor([0, 32, 64], dtype=torch.int32).npu()
    print('FA_FORWARD_START', flush=True)
    result = fa_all.FlashAttentionFunc.apply(
        q, k, v, q_args.npu(), k_args.npu(), mask.npu(), cu_q, cu_k,
        32, 32, 1.0 / (32 ** 0.5), 1, False,
    )
    torch.npu.synchronize()
    print('FA_BACKWARD_START', flush=True)
    result.backward(load('do').npu())
    torch.npu.synchronize()
    for name, actual in [('res', result), ('dq', q.grad), ('dk', k.grad), ('dv', v.grad)]:
        compare(name, actual, load(name), checks, tensors, atol=0.005, rtol=0.005,
                dk_exception=(name == 'dk'))


if __name__ == '__main__':
    execute('fa', dict(case=3, batch=2, heads=4, head_dim=32, seqlen=32,
                       input_shape=[64, 4, 32], dtype='bfloat16', mask_fn=1,
                       sparse_opt=False, reference='original saved golden subset'), run)
