"""Optional CUDA implementation of native finite-surface triangle clipping."""

import numpy as np
from functools import lru_cache


@lru_cache(maxsize=1)
def cuda_available():
    """Detect an installed CUDA-capable PyTorch without requiring it on CPU."""
    try:
        import torch
        return bool(torch.cuda.is_available())
    except (ImportError, OSError, RuntimeError):
        return False


def clipped_triangle_minima(corners, signed, polygon, first, second, tolerance):
    """Apply the CPU clip's ordered half-planes in float64 on CUDA."""
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError('CUDA clipping requested but no CUDA device is available')
    device = 'cuda'
    corners = torch.as_tensor(np.ascontiguousarray(corners), device=device, dtype=torch.float64)
    signed = torch.as_tensor(np.ascontiguousarray(signed), device=device, dtype=torch.float64)
    polygon = torch.as_tensor(np.ascontiguousarray(polygon), device=device, dtype=torch.float64)
    first = torch.as_tensor(np.ascontiguousarray(first), device=device, dtype=torch.float64)
    second = torch.as_tensor(np.ascontiguousarray(second), device=device, dtype=torch.float64)
    count, capacity = len(corners), 3 + 2 * len(polygon)
    positions = torch.zeros((count, capacity, 2), dtype=torch.float64, device=device)
    values = torch.zeros((count, capacity), dtype=torch.float64, device=device)
    positions[:, :3] = torch.stack((corners @ first, corners @ second), dim=-1)
    values[:, :3] = signed
    lengths = torch.full((count,), 3, dtype=torch.long, device=device)
    rows = torch.arange(count, device=device)[:, None]
    slots = torch.arange(capacity, device=device)[None, :]
    for index in range(len(polygon)):
        start, end = polygon[index], polygon[(index + 1) % len(polygon)]
        edge = end - start
        valid = slots < lengths[:, None]
        previous = torch.where(slots == 0, (lengths[:, None] - 1).clamp(min=0), slots - 1)
        prior_positions, prior_values = positions[rows, previous], values[rows, previous]
        distance = edge[0] * (positions[..., 1] - start[1]) - edge[1] * (positions[..., 0] - start[0])
        prior_distance = edge[0] * (prior_positions[..., 1] - start[1]) - edge[1] * (prior_positions[..., 0] - start[0])
        inside = distance >= -tolerance
        crossing, keep = valid & (inside != (prior_distance >= -tolerance)), valid & inside
        alpha = torch.where(crossing, prior_distance / (prior_distance - distance), 0.)
        intersection = prior_positions + alpha[..., None] * (positions - prior_positions)
        intersection_values = prior_values + alpha * (values - prior_values)
        event_mask = torch.stack((crossing, keep), dim=-1).reshape(count, -1)
        event_positions = torch.stack((intersection, positions), dim=2).reshape(count, -1, 2)
        event_values = torch.stack((intersection_values, values), dim=2).reshape(count, -1)
        lengths = event_mask.sum(dim=1)
        if bool(torch.any(lengths > capacity)):
            raise ValueError('clipped native triangle exceeds vertex capacity')
        output_slots = event_mask.cumsum(dim=1) - 1
        row_indices, event_indices = torch.nonzero(event_mask, as_tuple=True)
        destination = output_slots[row_indices, event_indices]
        positions, values = torch.zeros_like(positions), torch.zeros_like(values)
        positions[row_indices, destination] = event_positions[row_indices, event_indices]
        values[row_indices, destination] = event_values[row_indices, event_indices]
    values = torch.where(slots < lengths[:, None], values, float('inf'))
    return values.min(dim=1).values.cpu().numpy()
