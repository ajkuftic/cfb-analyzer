# cfb-report skill (retired 2026-08-10)

Superseded by the MCP server in `src/cfb_mcp/`.

The skill's real content was never the shell commands — it was the discipline:
dry-run before spending, surface every note, interpret rather than narrate, one
call per team. All of that now lives in `src/cfb_mcp/instructions.md`, which MCP
delivers to the model at connect, in any client, on any machine.

Kept rather than deleted so the guidance stays readable beside what replaced it.
It is not installed and not maintained. `install-skill.sh` is here for reference
only — running it would create symlinks into a path that no longer holds a live
skill.

To remove links a previous install created, run `scripts/uninstall-skill.sh`.
