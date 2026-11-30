"""Internal queue-guidance policy; actual routing costs are independent of it."""

from typing import Literal


HeuristicPolicy = Literal['baseline', 'gaussian_approximate']


def parse_heuristic_policy(value: str) -> HeuristicPolicy:
    if value == 'baseline':
        return 'baseline'
    if value == 'gaussian_approximate':
        return 'gaussian_approximate'
    raise ValueError(f'Unknown routing heuristic policy: {value}')
