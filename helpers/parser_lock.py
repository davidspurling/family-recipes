"""
One lock for ingredient-parser-nlp, used by scaling and nutrition.

The parser keeps one model per process and writes each line's working
results onto it, so two threads parsing at once could mix up their lines.
Whoever parses holds LOCK, one line at a time (a line takes about 1 ms).
"""
import threading

LOCK = threading.Lock()
