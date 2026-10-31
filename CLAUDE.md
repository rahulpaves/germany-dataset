# CLAUDE.md
## Git attribution
- Never add `Co-Authored-By: Claude ...` or `Claude-Session: ...` trailers to commit messages.
- Never add "Generated with Claude Code" or session links to PR descriptions.
- Commits must be authored by the human developer's git identity (user.name / user.email), never `Claude <noreply@anthropic.com>`. If the git identity is unset or is Claude, ask the user for their name and email before committing.
