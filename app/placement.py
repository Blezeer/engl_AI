import json
from dataclasses import dataclass
from pathlib import Path


LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
BLOCK_SIZE = 3
PASS_SCORE = 2


@dataclass(frozen=True)
class Question:
    prompt: str
    options: tuple[str, ...]
    answer: int


@dataclass(frozen=True)
class PlacementResult:
    next_position: int
    score: int
    level: str | None = None
    passed_a1: bool = True


def load_questions() -> tuple[Question, ...]:
    path = Path(__file__).with_name("data") / "placement.json"
    blocks = json.loads(path.read_text(encoding="utf-8"))
    questions = []
    for level in LEVELS:
        block = blocks[level]
        if len(block) != BLOCK_SIZE:
            raise ValueError(f"Expected {BLOCK_SIZE} questions for {level}")
        for item in block:
            options = tuple(item["options"])
            if len(options) != 3 or not 0 <= item["answer"] < len(options):
                raise ValueError(f"Invalid options or answer for {level}")
            questions.append(Question(item["prompt"], options, item["answer"]))
    return tuple(questions)


def grade_answer(position: int, score: int, correct: bool) -> PlacementResult:
    next_position = position + 1
    score += int(correct)
    if next_position % BLOCK_SIZE:
        return PlacementResult(next_position, score)

    block = position // BLOCK_SIZE
    if score < PASS_SCORE:
        return PlacementResult(next_position, 0, LEVELS[max(0, block - 1)], block > 0)
    if block == len(LEVELS) - 1:
        return PlacementResult(next_position, 0, LEVELS[-1])
    return PlacementResult(next_position, 0)

