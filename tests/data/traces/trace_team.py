"""A four-agent pipeline for the trace tests; it is never run."""


def build(excluded):
    def run(task):
        return {"answer": ""}

    return run
