"""FORGE-PLE: an engineering agent harness. Starts the WebSocket server the evaluator connects to."""
import taskbridge
from harness.controller import solve

if __name__ == "__main__":
    taskbridge.run(solve)
