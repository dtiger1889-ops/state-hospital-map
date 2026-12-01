"""Report which Parquet reader is installed. Run: python -I tools/federal_map/feeds/check_env.py"""
import sys

for name in ("pyarrow", "duckdb"):
    try:
        mod = __import__(name)
    except ImportError:
        continue
    print(f"parquet reader: {name} {mod.__version__}")
    sys.exit(0)
print("parquet reader: none")
sys.exit(1)
