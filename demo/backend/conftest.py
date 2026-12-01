import os

# Tests expect the CPU profile on every machine.
os.environ["AKITA_DEVICE"] = "cpu"
