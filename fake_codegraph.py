"""Controlled process for verify_suggestions.py. No access to an index."""
import json
import os
from pathlib import Path
import sys
import time

scenario = os.environ["SG_SCENARIO"]
operation, *args = sys.argv[1:]
record = Path(os.environ["SG_CALLS"])
repeat = record.exists()
with record.open("a", encoding="utf-8") as log:
    print(operation, file=log)

symbol = dict(id="channel-send", filePath="src/Channel.cs", startLine=5, name="Send", kind="method")
test = dict(filePath="tests/ChannelTests.cs", startLine=5, name="RejectsOversize", kind="method")
stamp = "2026-12-18T00:00:00.000Z"
if operation == "status":
    root, flag = args
    assert flag == "--json"
    if scenario == "stale" or (scenario == "drift" and repeat):
        stamp = "2026-12-17T00:00:00.000Z"
    result = dict(initialized=scenario != "missing", version="1.6.7", projectPath=root, lastIndexed=stamp,
                  worktreeMismatch=None, pendingChanges=dict(added=0, modified=int(scenario == "dirty"), removed=0),
                  unparsedLanguages=[], rebuildInProgress=scenario == "rebuild",
                  index=dict(state="complete", pendingRefs=int(scenario == "pending"),
                             reindexRecommended=False, filesNeedingReindex=0,
                             filesWithParseErrors=0, filesOverSizeLimit=0))
elif operation == "query":
    assert args[:-1] == ["Send", "--json", "--limit", "10", "--path"]
    result = [{"node": symbol}]
    if scenario == "timeout":
        time.sleep(20)
    if scenario == "empty":
        result = []
    if scenario == "ambiguous":
        result *= 2
    if scenario == "invalid":
        print("[broken")
        sys.exit(0)
    if scenario == "limit":
        print("Results truncated at 10; pass --limit to widen.", file=sys.stderr)
    if scenario == "warning":
        print("unknown warning", file=sys.stderr)
    if scenario == "overflow":
        print("x" * 100000, file=sys.stderr)
    if scenario == "crash":
        sys.exit(7)
elif operation == "impact":
    assert args[:-1] == ["Send", "--json", "--file", symbol["filePath"], "--path"]
    if scenario == "unsupported":
        sys.exit("unknown command: impact")
    if scenario == "wrong_symbol":
        symbol["id"] = "different"
    result = dict(symbol="Send", targets=[symbol], ambiguous=False,
                  file="wrong.cs" if scenario == "wrong_file" else symbol["filePath"],
                  filteredOut=scenario in ("fallback", "fallback_flag"),
                  truncated=scenario == "cut", nodeCount=2, affected=[symbol, test])
    if scenario == "fallback":
        symbol.update(id="other", filePath="other/Channel.cs")
        result["note"] = 'no definition of "Send" matches file "src/Channel.cs" — showing all definitions instead.'
    if scenario == "missing_flag":
        del result["filteredOut"]
else:
    sys.exit("unexpected operation")
print(json.dumps(result))
