"""
Layer 1 bridge — sys.path injection so Layer 2 modules can import Layer 1
tools regardless of working directory.
"""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ensure_layer1_on_path():
    if PROJECT_ROOT not in sys.path:
        sys.path.insert(0, PROJECT_ROOT)


_ensure_layer1_on_path()


def get_wallet_investigator():
    try:
        from wallet_investigator import WalletInvestigator
        return WalletInvestigator
    except ImportError as e:
        raise ImportError(
            f"Cannot import WalletInvestigator from Layer 1. "
            f"Ensure wallet_investigator.py exists at {PROJECT_ROOT}. "
            f"Original error: {e}"
        )


def get_multi_hop_tracer():
    try:
        from multi_hop_tracer import MultiHopTracer
        return MultiHopTracer
    except ImportError as e:
        raise ImportError(
            f"Cannot import MultiHopTracer from Layer 1. "
            f"Ensure multi_hop_tracer.py exists at {PROJECT_ROOT}. "
            f"Original error: {e}"
        )
