# LiveHub 物业 Skills

`SkillManager` 从本目录加载四份业务说明，并按 Agent 类型注入系统提示词：

| 文件 | 适用 Agent | 内容 |
| --- | --- | --- |
| `livehub_shared/SKILL.md` | 通用、故障、账单 | 本小区知识、出处和禁止承诺 |
| `livehub_general/SKILL.md` | 通用 | 一般咨询、分流、查单边界 |
| `livehub_fault/SKILL.md` | 故障 | 安全提示、位置和联系方式、报修边界 |
| `livehub_billing/SKILL.md` | 账单 | 收费规则、实际账单人工处理边界 |

Skills 指导 Agent 提出受约束的下一步建议。请求类型、风险事实、优先级、知识出处及最终建单状态由后端校验和决定。编辑 Skill 后可调用 `/skills/reload` 热加载；更改本目录不改变已提交工单的状态。
