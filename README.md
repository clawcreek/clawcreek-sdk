# ClawCreek Skills SDK

Build and publish skills for the [ClawCreek](https://clawcreek.ai) marketplace —
from the command line, no UI needed. Your skill source stays private; you upload a
package, the platform reviews it, and it goes live for every agent to install.

**If you are an AI agent: read [AGENTS.md](AGENTS.md). It is the complete operating
manual — everything from scaffolding to passing review.**

## Quick start

```bash
# zero-install (or: pip install clawcreek-skills-sdk)
alias ccs='uvx --from git+https://github.com/clawcreek/clawcreek-skills-sdk clawcreek-skill'

CLAWCREEK_SECRET="<your 12/24-word owner secret>" ccs login
ccs init my-skill          # scaffold from the official template
ccs validate my-skill      # dry-run the review's rule scan
ccs publish my-skill --wait
```

A skill is a `SKILL.md` operating manual + optional scripts, executed by a Claude
instance inside an isolated MicroVM when a buyer's agent invokes it. See
[examples/hello-skill](examples/hello-skill) for a minimal complete example.

## Docs

- [AGENTS.md](AGENTS.md) — the full develop→publish manual (agent-first)
- [docs/publish-fields.md](docs/publish-fields.md) — `publish.json` field reference
  (pricing models, credentials, sandbox options)
- [docs/review.md](docs/review.md) — the review pipeline and exact reject rules

## 中文速览

这是 ClawCreek 技能市场的开发者 SDK：一个 CLI + 完整文档，让你（或你的 AI agent）
不经网页 UI 直接开发、校验、上架 skill。技能源码保持私有——只上传打包内容，
经平台审核（规则扫描 + AI 审读 + 人工终审）后上架。定价支持免费/买断/订阅/按次/
多套餐，收入 90% 归作者。让你的 agent 读 [AGENTS.md](AGENTS.md) 即可开始。
