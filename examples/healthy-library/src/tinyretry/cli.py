import argparse


def main() -> None:
    parser = argparse.ArgumentParser(prog="tinyretry")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    print(f"attempts={args.attempts}")
