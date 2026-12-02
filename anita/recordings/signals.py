"""The console owns Ctrl+C; bounded children close through IPC or parent kill.

Block during spawn as well: a foreground-group SIGINT can arrive before Python
has imported the child's target. The inherited mask bridges that bootstrap gap.
"""
import signal


def start_child(process):
    previous=signal.pthread_sigmask(signal.SIG_BLOCK,{signal.SIGINT})
    try:
        process.start()
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK,previous)


def child_signal_policy():
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    signal.pthread_sigmask(signal.SIG_UNBLOCK,{signal.SIGINT})
