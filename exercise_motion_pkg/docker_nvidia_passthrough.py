"""Compatibility imports for the runner and external launch scripts."""
from .infrastructure.docker_nvidia_passthrough import direct_device_args, docker_gpu_args

__all__ = ["direct_device_args", "docker_gpu_args"]
