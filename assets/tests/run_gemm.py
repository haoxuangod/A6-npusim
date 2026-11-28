"""Previous grouped GEMM kernel with the previous CPU FP32 reference test."""
from pathlib import Path
import sys

import torch
from support import compare, execute


def run(checks, tensors):
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'sources'))
    from test_A6_gmm import group_gemm_split_m_triton, group_gemm_split_m_high

    torch.manual_seed(0)
    splits = [5, 16, 30, 7]
    a = torch.randn(sum(splits), 64, dtype=torch.float16)
    b = torch.randn(len(splits), 64, 64, dtype=torch.float16)
    expected = group_gemm_split_m_high(a, b, splits)
    tensors['inputs'] = {'a': a, 'b': b}
    print('GROUP_GEMM_START', flush=True)
    actual = group_gemm_split_m_triton(a.npu(), b.npu(), splits)
    compare('c', actual, expected, checks, tensors, atol=0.001, rtol=0.001)


if __name__ == '__main__':
    execute('gemm', dict(m_splits=[5, 16, 30, 7], N=64, K=64, seed=0,
                         input_dtype='float16', output_dtype='float32',
                         grid=[14], block=[16, 32, 32], reference='CPU FP32'), run)
