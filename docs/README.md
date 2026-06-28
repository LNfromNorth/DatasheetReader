# DatasheetReader 文档

文档按受众和用途分为四类。

## 用户文档

- `user/quick-start.md` - 从安装到生成 KiCad symbol 的最短路径。
- `user/multi-target-datasheets.md` - STM32、VL817 这类多目标 datasheet 的选择流程。
- `user/deepseek-runbook.md` - DeepSeek 端到端运行手册和常见环境问题。

## 开发者文档

- `developer/extending.md` - 如何接入新的 EDA 后端和新的 LLM provider。
- `developer/llm-provider-guide.md` - LLM provider 分层和 DeepSeek provider 示例。
- `developer/code-classification.md` - 当前代码模块职责说明。

## 设计文档

- `design/design-goals.md` - 产品定位、证据驱动原则和目标产物。
- `design/implementation-design.md` - 实现设计、技术栈和模块规划。

## 运维与发布

- `operations/github-publish.md` - GitHub 发布前检查、Git 迁移和 push 步骤。

本地运行日志、PDF、输出目录和 `.env` 不属于文档发布内容，已通过 `.gitignore` 排除。
