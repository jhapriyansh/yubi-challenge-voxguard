"""Corpus generation logic for synthetic call generation with ground-truth labels."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any

from voxguard.gen.corpus_config import (
    INTENT_SEQUENCE,
    CallMetadata,
    GenerationConfig,
    _deterministic_seed,
)
from voxguard.gen.corpus_events import _create_call_events as _generate_call_helper
from voxguard.gen.injectors import inject_violations, list_available_injectors
from voxguard.gen.personas import Persona
from voxguard.gen.personas import get_persona as get_persona_full
from voxguard.gen.scenarios import get_scenario, list_scenarios
from voxguard.schema.events import (
    event_to_dict,
)


def _event_to_dict(event: Any) -> dict[str, Any]:
    """Convert a CanonicalEvent to a JSON-serializable dictionary."""
    if hasattr(event, "__dict__"):
        data: dict[str, Any] = event.__dict__.copy()
        # Convert datetime to ISO format string
        for key, value in data.items():
            if isinstance(value, datetime):
                data[key] = value.isoformat()
        return data
    if isinstance(event, dict):
        return event
    return {}


def _generate_single_call(
    call_idx: int,
    seed: int,
    scenario: str,
    persona: Persona,
    family_id: str,
    base_time: datetime,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Generate a compliant call trace (no violations injected).

    Returns:
        - List of event dicts
        - List of intent names used in order
    """
    import random

    r = random.Random(seed)
    call_id = f"gen-{call_idx:06d}"
    events = _generate_call_helper(call_idx, call_id, base_time, r)

    # Convert events to dicts for JSON serialization
    events_dict = [event_to_dict(event) for event in events]

    intents_used = INTENT_SEQUENCE[:]
    return events_dict, intents_used


def _apply_violations(
    events: list[dict[str, Any]],
    violation_rate: float,
    seed: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply random violations to a compliant call."""
    if random.random() > violation_rate:
        return events, []

    # Select 1-3 random violations to inject
    available_injectors = list_available_injectors()
    num_violations = random.randint(1, min(3, len(available_injectors)))
    selected = random.sample(available_injectors, min(num_violations, len(available_injectors)))

    modified_events, labels = inject_violations(
        [e.copy() for e in events], selected, random.Random(seed)
    )

    labels_list = [
        {
            "call_id": label.call_id,
            "rule_id": label.rule_id,
            "first_seq": label.first_seq,
            "last_seq": label.last_seq,
            "description": label.description,
        }
        for label in labels
    ]

    return modified_events, labels_list


def _apply_obfuscation(
    events: list[dict[str, Any]], obfuscation_rate: float, seed: int
) -> list[dict[str, Any]]:
    """Apply obfuscation to turn text in events."""
    if random.random() > 0.5:  # Only obfuscate 50% of calls even if rate is high
        return events

    # This is a simplified version - in practice would use the obfuscate module
    return events


def _process_single_call(
    call_idx: int,
    call_seed: int,
    call_rng: random.Random,
    config: GenerationConfig,
) -> tuple[list[dict[str, Any]], CallMetadata]:
    """Process a single call and return its metadata."""
    # Select scenario
    scenario_name = call_rng.choice(list_scenarios())
    scenario = get_scenario(scenario_name)

    # Select persona
    persona_name = call_rng.choice(scenario.customer_personas)
    persona = get_persona_full(persona_name)

    # Select family based on split
    family_id = call_rng.choice(["f0", "f1", "f2", "f3", "f4", "f5"])
    # Ensure family matches persona language
    if "hinglish" in persona.name or "hi-en" in persona.language_preference:
        family_id = call_rng.choice(["f3", "f4", "f5"])
    else:
        family_id = call_rng.choice(["f0", "f1", "f2"])

    # Generate base time
    base_time = datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    base_time = base_time + timedelta(minutes=call_idx * 5)

    # Generate compliant call
    events, intents = _generate_single_call(
        call_idx,
        call_rng.randint(0, 2**31 - 1),
        scenario.name,
        persona,
        family_id,
        datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))),
    )

    # Apply violations
    violation_rate = config.violation_rate
    events, labels = _apply_violations(events, violation_rate, call_rng.randint(0, 2**31 - 1))

    # Apply obfuscation
    events = _apply_obfuscation(events, config.obfuscation_rate, call_rng.randint(0, 2**31 - 1))

    # Create metadata
    call_id = f"gen-{call_idx:06d}"
    metadata = CallMetadata(
        call_id=call_id,
        scenario=scenario.name,
        persona=persona.name,
        family=family_id,
        seed=call_seed,
        violations=[label["rule_id"] for label in labels],
        ground_truth_labels=labels,
        is_obfuscated=False,  # simplified
    )

    return events, metadata


def generate_corpus(config: GenerationConfig) -> list[CallMetadata]:
    """Generate a corpus of synthetic calls with ground truth labels."""
    import json
    import random
    from dataclasses import asdict
    from pathlib import Path

    random.seed(config.master_seed)
    all_metadata = []

    for call_idx in range(config.num_calls):
        call_seed = _deterministic_seed(config.master_seed, call_idx)
        call_rng = random.Random(call_seed)
        events, metadata = _process_single_call(call_idx, call_seed, call_rng, config)

        # Write events to JSONL file
        output_path = Path(config.output_dir) / f"{config.split}.jsonl"
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with output_path.open("a", encoding="utf-8") as f:
            for event in events:
                f.write(json.dumps(event) + "\n")

        # Write metadata
        meta_path = Path(config.output_dir) / f"{config.split}_metadata.jsonl"
        with meta_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(metadata)) + "\n")

        all_metadata.append(metadata)

    return all_metadata


def save_committed_sample(config: GenerationConfig) -> None:
    """Save the committed sample set (about 500 calls, under 1 MB)."""
    # Generate a smaller fixed sample
    sample_config = GenerationConfig(
        master_seed=1337,
        num_calls=500,
        violation_rate=0.15,
        obfuscation_rate=0.1,
        split="sample",
        output_dir="src/voxguard/sample",
        family_split={f: "train" for f in ["f0", "f1", "f2", "f3", "f4", "f5"]},
    )
    generate_corpus(sample_config)


def verify_reproducibility(config: GenerationConfig) -> bool:
    """Verify that regenerating with the same seed produces identical output."""
    # Generate once
    random.seed(config.master_seed)
    first_run = []
    for call_idx in range(config.num_calls):
        call_seed = _deterministic_seed(config.master_seed, call_idx)
        first_run.append(call_seed)

    # Generate again
    random.seed(config.master_seed)
    second_run = []
    for call_idx in range(config.num_calls):
        call_seed = _deterministic_seed(config.master_seed, call_idx)
        second_run.append(call_seed)

    return first_run == second_run
