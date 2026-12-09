# pairwise comparison code herefrom dataclasses import dataclass
from typing import Optional

CROSS_MODEL = "cross-model"
WITHIN_MODEL = "within-model"


@dataclass
class PairwiseComparison:
    output_a_id: int
    output_b_id: int
    comparison_type: str
    behavioral_disagreement: Optional[float] = None
    structure_score: Optional[float] = None
    dependency_overlap: Optional[float] = None
    comparison_id: Optional[int] = None

    def is_cross_model(self):
        """Return True if the two outputs came from different models."""
        return self.comparison_type == CROSS_MODEL