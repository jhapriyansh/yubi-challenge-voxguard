"""Benchmark runner capturing environment metadata and executing workloads."""

from __future__ import annotations

import json
import os
import platform
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:
    import psutil  # type: ignore[import-untyped]
except ImportError:
    psutil = None


@dataclass(frozen=True, slots=True)
class EnvironmentMetadata:
    """Captured environment metadata for benchmark reproducibility."""

    cpu_model: str
    cpu_cores: int
    cpu_threads: int
    ram_total_gb: float
    os_name: str
    os_version: str
    python_version: str
    python_implementation: str
    docker: bool
    pinned_packages: dict[str, str]
    timestamp: str


@dataclass(frozen=True, slots=True)
class BenchmarkConfig:
    """Configuration for benchmark runs."""

    num_calls: int = 100_000
    num_shards_list: tuple[int, ...] = (1, 2, 4, 8)
    seeds: tuple[int, ...] = (0, 1, 2, 3, 4)
    output_dir: Path = Path("docs/benchmarks")


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    """Result of a single benchmark run."""

    config: BenchmarkConfig
    environment: EnvironmentMetadata
    throughput: dict[str, Any]
    latency: dict[str, Any]
    quality: dict[str, Any]
    chaos: dict[str, Any]
    memory: dict[str, Any]
    profiling: dict[str, Any] | None = None


def capture_environment() -> EnvironmentMetadata:
    """Capture current environment metadata."""
    # CPU info
    cpu_model = platform.processor() or "unknown"
    if psutil is not None:
        cpu_cores = psutil.cpu_count(logical=False) or 1
        cpu_threads = psutil.cpu_count(logical=True) or 1
        ram = psutil.virtual_memory()
        ram_total_gb = round(ram.total / (1024**3), 2)
    else:
        cpu_cores = os.cpu_count() or 1
        cpu_threads = os.cpu_count() or 1
        ram_total_gb = 0.0

    # OS
    os_name = platform.system()
    os_version = platform.release()

    # Python
    python_version = platform.python_version()
    python_implementation = platform.python_implementation()

    # Docker detection
    docker = os.path.exists("/.dockerenv") or os.environ.get("DOCKER_CONTAINER") == "true"

    # Pinned packages (from requirements.lock)
    pinned_packages = {}
    req_lock = Path("requirements.lock")
    if req_lock.exists():
        for line in req_lock.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                parts = line.split("==")
                if len(parts) == 2:
                    pinned_packages[parts[0]] = parts[1]

    return EnvironmentMetadata(
        cpu_model=cpu_model,
        cpu_cores=cpu_cores,
        cpu_threads=cpu_threads,
        ram_total_gb=ram_total_gb,
        os_name=os_name,
        os_version=os_version,
        python_version=python_version,
        python_implementation=python_implementation,
        docker=docker,
        pinned_packages=pinned_packages,
        timestamp=datetime.now(UTC).isoformat(),
    )


class BenchmarkRunner:
    """Runs benchmarks and writes JSON results."""

    def __init__(self, config: BenchmarkConfig | None = None) -> None:
        self._config = config or BenchmarkConfig()
        self._config.output_dir.mkdir(parents=True, exist_ok=True)
        self._environment = capture_environment()

    def run_all(self) -> BenchmarkResult:
        """Run all benchmark suites."""
        from voxguard.bench.chaos_bench import run_chaos_benchmarks
        from voxguard.bench.latency import run_latency_benchmarks
        from voxguard.bench.memory import run_memory_benchmarks
        from voxguard.bench.profiling import run_profiling_benchmarks
        from voxguard.bench.quality import run_quality_benchmarks
        from voxguard.bench.throughput import run_throughput_benchmarks

        throughput = run_throughput_benchmarks(self._config, self._environment)
        latency = run_latency_benchmarks(self._config, self._environment)
        quality = run_quality_benchmarks(self._config, self._environment)
        chaos = run_chaos_benchmarks(self._config, self._environment)
        memory = run_memory_benchmarks(self._config, self._environment)
        profiling = run_profiling_benchmarks(self._config, self._environment)

        return BenchmarkResult(
            config=self._config,
            environment=self._environment,
            throughput=throughput,
            latency=latency,
            quality=quality,
            chaos=chaos,
            memory=memory,
            profiling=profiling,
        )

    def write_results(self, result: BenchmarkResult) -> None:
        """Write benchmark results to JSON files."""
        timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")

        # Write full result
        full_path = self._config.output_dir / f"benchmarks_{timestamp}.json"
        full_path.write_text(json.dumps(asdict(result), indent=2, default=str))

        # Write individual sections
        for section, data in [
            ("throughput", result.throughput),
            ("latency", result.latency),
            ("quality", result.quality),
            ("chaos", result.chaos),
            ("memory", result.memory),
            ("profiling", result.profiling),
        ]:
            if data:
                section_path = self._config.output_dir / f"{section}_{timestamp}.json"
                section_path.write_text(json.dumps(data, indent=2, default=str))


def run_benchmarks(config: BenchmarkConfig | None = None) -> BenchmarkResult:
    """Convenience function to run all benchmarks."""
    runner = BenchmarkRunner(config)
    result = runner.run_all()
    runner.write_results(result)
    return result
