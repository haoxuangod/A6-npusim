import triton
import triton.language as tl
import torch
import torch_npu
import numpy as np
import pytest

CORE_NUM = 28
DEV = "npu"

def group_gemm_split_m_high(A, B, split_sizes):
    """高精度真值 (CPU FP32)"""
    A_parts = torch.split(A, split_sizes, dim=0)
    results = [torch.matmul(a.float(), b.float().transpose(0, 1)) for a, b in zip(A_parts, B)]
    return torch.cat(results, dim=0)

@triton.jit
def group_gemm_split_m_kernel(
    a_ptr, b_ptr, c_ptr,
    lut_g_size,
    avg_group_size, fp_ratio,
    G, N, K,
    stride_am, stride_ak,
    stride_bg, stride_bn, stride_bk,
    stride_cm, stride_cn,
    BLOCK_SIZE_M: tl.constexpr,
    BLOCK_SIZE_N: tl.constexpr,
    BLOCK_SIZE_K: tl.constexpr,
):
    pid = tl.program_id(0)
    num_core = tl.num_programs(0)

    # 计算全局总BlockM数
    num_blocks_m_global = 0
    for g in range(G):
        g_size = tl.load(lut_g_size + g)
        num_blocks_m_global += tl.cdiv(g_size, BLOCK_SIZE_M)
    num_blocks_n = tl.cdiv(N, BLOCK_SIZE_N)
    total_blocks = num_blocks_m_global * num_blocks_n

    # 增量计算参数
    g_last = 0
    m_start_base = 0
    num_blocks_m_accum = 0

    for block_idx in range(pid, total_blocks, num_core):
        pid_mb_global = block_idx // num_blocks_n
        pid_n = block_idx % num_blocks_n

        g_now = 0
        g_size_now = 0
        
        # 动态Group映射 (保留原始O(G)搜索逻辑以验证正确性)
        found = 1
        for g in range(g_last, G):
            if found:
                g_size = tl.load(lut_g_size + g)
                g_blocks = tl.cdiv(g_size, BLOCK_SIZE_M)
                m_start_base += g_size
                if (num_blocks_m_accum + g_blocks) > pid_mb_global:
                    g_now = g
                    g_last = g
                    g_size_now = g_size
                    found = 0
                    num_blocks_m_accum -= g_blocks
                    m_start_base -= g_size
                num_blocks_m_accum += g_blocks

        pid_mb_in_g = pid_mb_global - num_blocks_m_accum
        m_start = m_start_base + pid_mb_in_g * BLOCK_SIZE_M
        remaining_m = g_size_now - pid_mb_in_g * BLOCK_SIZE_M
        m_size = min(BLOCK_SIZE_M, remaining_m)
        
        offs_n = pid_n * BLOCK_SIZE_N + tl.arange(0, BLOCK_SIZE_N)
        offs_k = tl.arange(0, BLOCK_SIZE_K)
        offs_m = tl.arange(0, BLOCK_SIZE_M)

        a_ptrs_base = a_ptr + (m_start + offs_m[:, None]) * stride_am + offs_k[None, :] * stride_ak
        b_ptrs_base = b_ptr + (g_now * stride_bg) + \
                    (offs_n[:, None] * stride_bn + offs_k[None, :] * stride_bk)

        msk_m = offs_m < m_size
        msk_n = offs_n < N

        accumulator = tl.zeros((BLOCK_SIZE_M, BLOCK_SIZE_N), dtype=tl.float32)
        
        for k in range(0, tl.cdiv(K, BLOCK_SIZE_K)):
            a_ptrs = a_ptrs_base + k * BLOCK_SIZE_K * stride_ak
            b_ptrs = b_ptrs_base + k * BLOCK_SIZE_K * stride_bk
            msk_k = offs_k < (K - k * BLOCK_SIZE_K)

            a = tl.load(a_ptrs, mask=msk_m[:, None] & msk_k[None, :], other=0.0)
            b = tl.load(b_ptrs, mask=msk_n[:, None] & msk_k[None, :], other=0.0)
            accumulator = tl.dot(a, tl.trans(b), accumulator)

        c_ptrs = c_ptr + (m_start + offs_m[:, None]) * stride_cm + offs_n[None, :] * stride_cn    
        tl.store(c_ptrs, accumulator, mask=msk_m[:, None] & msk_n[None, :])


def group_gemm_split_m_triton(a, b, m_splits):
    device = a.device
    assert a.shape[0] == sum(m_splits)
    assert b.shape[0] == len(m_splits)
    G, N, K = b.shape

    avg_group_size = sum(m_splits) // G
    avg_group_size = avg_group_size if avg_group_size == triton.next_power_of_2(avg_group_size) \
                                    else triton.next_power_of_2(avg_group_size) // 2

    lut_g_size = []
    full_blocks = 0
    partial_blocks = 0
    for g_idx, m_size in enumerate(m_splits):
        lut_g_size.append(m_size)
        full_blocks += m_size // avg_group_size
        partial_blocks += 1 if m_size % avg_group_size != 0 else 0

    lut_g_size = torch.tensor(lut_g_size, dtype=torch.int32, device=device)
    fp_ratio = full_blocks / (full_blocks + partial_blocks)
    if fp_ratio >= 0.95: fp_ratio = 10
    elif fp_ratio <= 0.05: fp_ratio = 0
    else: fp_ratio = round(fp_ratio / 0.1) * 1

    c = torch.empty((a.shape[0], N), device=device, dtype=torch.float32)
    grid = (CORE_NUM // 2,)
    
    # 使用较小的Tile适配小规模测试
    BLOCK_SIZE_M = 16
    BLOCK_SIZE_N = 32
    BLOCK_SIZE_K = 32
    
    group_gemm_split_m_kernel[grid](
        a, b, c,
        lut_g_size, avg_group_size, fp_ratio,
        G, N, K,
        a.stride(0), a.stride(1),
        b.stride(0), b.stride(1), b.stride(2),
        c.stride(0), c.stride(1),
        BLOCK_SIZE_M=BLOCK_SIZE_M, BLOCK_SIZE_N=BLOCK_SIZE_N, BLOCK_SIZE_K=BLOCK_SIZE_K,
    )
    return c


def group_gemm_split_m_aclnn(A, B, split_sizes):
    x = [A]
    weight = [B.transpose(1, 2).contiguous()]
    group_list = torch.tensor(np.cumsum(split_sizes), dtype=torch.int64, device=A.device)
    npu_out = torch_npu.npu_grouped_matmul(x, weight, group_list=group_list, split_item=3, group_type=0)
    return torch.cat(npu_out, dim=0)


# ✅ 精简为单个最小可验证用例
@pytest.mark.parametrize("dtype", [torch.float16], ids=["fp16"])
def test_group_gemm_minimal(dtype):
    # torch.npu.set_device(0)
    torch.manual_seed(0)

    # 精心设计的变长split: 
    # - 包含完整block (16)
    # - 包含不完整尾部block (5, 7)  
    # - 包含跨多个block的组 (30)
    # - G=4 足以验证LUT搜索和g_last增量逻辑
    m_splits = [5, 16, 30, 7]   # Sum_M = 58
    G = len(m_splits)
    N = 64
    K = 64

    A = torch.randn(sum(m_splits), K, device="cpu", dtype=dtype).to(DEV)
    B = torch.randn(G, N, K, device="cpu", dtype=dtype).to(DEV)

    true_output = group_gemm_split_m_high(A.cpu(), B.cpu(), m_splits)
    triton_output = group_gemm_split_m_triton(A, B, m_splits)
    aclnn_output = group_gemm_split_m_aclnn(A, B, m_splits).to(torch.float32)

    # 同时验证Triton与ACLNN对齐、以及与CPU真值的合理偏差
    assert torch.allclose(triton_output, aclnn_output, atol=1e-3, rtol=1e-3), \
        f"Triton vs ACLNN mismatch:\n{triton_output}\nvs\n{aclnn_output}"
    assert torch.allclose(triton_output, true_output.to(DEV), atol=5e-2, rtol=5e-2), \
        "Triton vs CPU FP32 true value deviation too large"