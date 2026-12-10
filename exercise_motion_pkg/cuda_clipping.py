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
        # Pure GPU scatter without per-edge GPU->CPU syncs (torch.nonzero / bool(any)).
        # Inactive events scatter to the dedicated dummy slot `capacity` then slice [:capacity].
        output_slots = (event_mask.cumsum(dim=1) - 1).clamp(min=0, max=capacity - 1)
        pos_buf = torch.zeros((count, capacity + 1, 2), dtype=torch.float64, device=device)
        val_buf = torch.zeros((count, capacity + 1), dtype=torch.float64, device=device)
        dst = torch.where(event_mask, output_slots, capacity)
        pos_buf.scatter_(1, dst.unsqueeze(-1).expand(-1, -1, 2), event_positions)
        val_buf.scatter_(1, dst, event_values)
        positions = pos_buf[:, :capacity]
        values = val_buf[:, :capacity]
    if bool(torch.any(lengths > capacity)):
        raise ValueError('clipped native triangle exceeds vertex capacity')
    values = torch.where(slots < lengths[:, None], values, float('inf'))
    return values.min(dim=1).values.cpu().numpy()


def native_min_signed_distance_cuda(vertices, triangles, normal, offset, polygon_2d, first, second, tolerance):
    """Full frame-batched classification + Sutherland-Hodgman clipping on CUDA (float64)."""
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError('CUDA clipping requested but no CUDA device is available')
    device = 'cuda'
    verts_t = torch.as_tensor(np.ascontiguousarray(vertices), device=device, dtype=torch.float64)
    tris_t = torch.as_tensor(np.ascontiguousarray(triangles), device=device, dtype=torch.long)
    normal_t = torch.as_tensor(np.ascontiguousarray(normal), device=device, dtype=torch.float64)
    poly_t = torch.as_tensor(np.ascontiguousarray(polygon_2d), device=device, dtype=torch.float64)
    first_t = torch.as_tensor(np.ascontiguousarray(first), device=device, dtype=torch.float64)
    second_t = torch.as_tensor(np.ascontiguousarray(second), device=device, dtype=torch.float64)

    signed = torch.einsum('fvc,c->fv', verts_t, normal_t) - float(offset)
    proj_u = torch.einsum('fvc,c->fv', verts_t, first_t)
    proj_v = torch.einsum('fvc,c->fv', verts_t, second_t)
    projected = torch.stack((proj_u, proj_v), dim=-1)  # (F, V, 2)

    tri_proj = projected[:, tris_t]  # (F, T, 3, 2)
    tri_signed = signed[:, tris_t]   # (F, T, 3)
    edges = torch.roll(poly_t, -1, dims=0) - poly_t  # (E, 2)
    relative = tri_proj.unsqueeze(3) - poly_t.view(1, 1, 1, -1, 2)
    sides = edges.view(1, 1, 1, -1, 2)[..., 0] * relative[..., 1] - edges.view(1, 1, 1, -1, 2)[..., 1] * relative[..., 0]

    inside = (sides >= -tolerance).all(dim=(2, 3))       # (F, T)
    outside = (sides < -tolerance).all(dim=2).any(dim=2) # (F, T)
    tri_min = tri_signed.min(dim=2).values               # (F, T)
    inf_val = torch.tensor(float('inf'), dtype=torch.float64, device=device)
    minimum = torch.where(inside, tri_min, inf_val).min(dim=1).values  # (F,)

    boundary_mask = (~inside) & (~outside)
    bf, bt = torch.nonzero(boundary_mask, as_tuple=True)
    count = int(bf.numel())
    if count > 0:
        b_proj = tri_proj[bf, bt]      # (C, 3, 2)
        b_signed = tri_signed[bf, bt]  # (C, 3)
        capacity = 3 + 2 * len(polygon_2d)
        positions = torch.zeros((count, capacity, 2), dtype=torch.float64, device=device)
        values = torch.zeros((count, capacity), dtype=torch.float64, device=device)
        positions[:, :3] = b_proj
        values[:, :3] = b_signed
        lengths = torch.full((count,), 3, dtype=torch.long, device=device)
        rows = torch.arange(count, device=device)[:, None]
        slots = torch.arange(capacity, device=device)[None, :]
        for index in range(len(polygon_2d)):
            start, end = poly_t[index], poly_t[(index + 1) % len(polygon_2d)]
            edge = end - start
            valid = slots < lengths[:, None]
            previous = torch.where(slots == 0, (lengths[:, None] - 1).clamp(min=0), slots - 1)
            prior_positions, prior_values = positions[rows, previous], values[rows, previous]
            distance = edge[0] * (positions[..., 1] - start[1]) - edge[1] * (positions[..., 0] - start[0])
            prior_distance = edge[0] * (prior_positions[..., 1] - start[1]) - edge[1] * (prior_positions[..., 0] - start[0])
            in_half = distance >= -tolerance
            crossing, keep = valid & (in_half != (prior_distance >= -tolerance)), valid & in_half
            alpha = torch.where(crossing, prior_distance / (prior_distance - distance), 0.)
            intersection = prior_positions + alpha[..., None] * (positions - prior_positions)
            intersection_values = prior_values + alpha * (values - prior_values)
            event_mask = torch.stack((crossing, keep), dim=-1).reshape(count, -1)
            event_positions = torch.stack((intersection, positions), dim=2).reshape(count, -1, 2)
            event_values = torch.stack((intersection_values, values), dim=2).reshape(count, -1)
            lengths = event_mask.sum(dim=1)
            output_slots = (event_mask.cumsum(dim=1) - 1).clamp(min=0, max=capacity - 1)
            pos_buf = torch.zeros((count, capacity + 1, 2), dtype=torch.float64, device=device)
            val_buf = torch.zeros((count, capacity + 1), dtype=torch.float64, device=device)
            dst = torch.where(event_mask, output_slots, capacity)
            pos_buf.scatter_(1, dst.unsqueeze(-1).expand(-1, -1, 2), event_positions)
            val_buf.scatter_(1, dst, event_values)
            positions = pos_buf[:, :capacity]
            values = val_buf[:, :capacity]
        if bool(torch.any(lengths > capacity)):
            raise ValueError('clipped native triangle exceeds vertex capacity')
        clipped_min = torch.where(slots < lengths[:, None], values, inf_val).min(dim=1).values
        minimum.scatter_reduce_(0, bf, clipped_min, reduce='amin', include_self=True)
    return minimum.cpu().numpy()
