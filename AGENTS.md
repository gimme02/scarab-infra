# CPU Microarchitecture research interface

- Communicate with the user in Korean.
- This is the independent research clone at `/home/cmk/projects/cpu-microarchitecture/scarab-infra`, branch `codex/research-infra`.
- `/home/cmk/scarab-infra-renew` is the read-only porting reference. Preserve its working tree, descriptors, caches, and experiment results.
- Read `docs/research-port.md` before changing history, results, or the analysis framework.
- Use SCI MCP for Scarab build, simulation, status, collection, and result comparison. Do not invoke compilers, make, or Scarab directly, and do not create independent raw-stat parsers.
- For this checkout's MCP process use `SCI_REPO` pointing here. Keep upstream agent guardrails enabled.
- The current chat's pre-existing built-in MCP connection may still point to the old checkout until reconnection. Verify the configured path before launches; the project-scoped stdio MCP endpoint can be used directly during setup.
- Descriptor originals live in the local control project's `projects/<project>/descriptors/`. This checkout's `json/` entries link to each server project's descriptor copy.
- Keep existing upstream image, build, trace-download, and scheduling behavior when porting research features.
- Run the two unittest discovery commands in `docs/research-port.md` after relevant changes. Synthetic collector tests are allowed; production stat collection stays behind SCI.
- Before answering architecture questions read `graphify-out/GRAPH_REPORT.md` if available. After code edits run `/home/cmk/.local/bin/graphify update .` to refresh the code graph.
- Do not commit generated logs, graph outputs, binary caches, real experiment output, or populated notebook outputs. Commit source changes with a clear scope; do not push or publish without a user request.
