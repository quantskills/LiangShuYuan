# Alpha 健康监控

用于监控 Alpha 数据质量和状态变化，并记录基线、告警与恢复过程。比如先用一组日频因子结果运行 demo，查看均值漂移和持续异常如何进入审计记录。

核心功能：

- 按阶段检查输入数据，识别均值漂移、异常状态和恢复。
- 保存基线、告警状态与审计记录，支持重复运行和结果追踪。
- 输出生产格式的健康结果，便于接入后续研究或监控流程。
- 提供离线 demo、示例数据、视频和完整测试。

当前 demo 使用合成数据。接入实际环境时，请提供生产结果和对应基线，再按 `alpha_health_monitor/SKILL.md` 配置输入。
输出可直接用于人工检查，也可作为后续监控任务的输入。

## 快速开始

安装 Python 3.11，在本文件所在目录打开 PowerShell：

```powershell
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements.delivery.txt
& $py alpha_health_monitor\scripts\build.py
& $py demo\alpha_delivery.py --output artifacts\alpha-delivery
```

测试：

```powershell
& $py -m pytest -q tests alpha_health_monitor\scripts
```

结果在 `artifacts/alpha-delivery/` 和 `evidence/alpha/`；验证记录见 `verification.json`，测试输出见 `test.log`。演示视频：[demo.mp4](alpha_health_monitor/demo.mp4)。

使用说明：[SKILL.md](alpha_health_monitor/SKILL.md)；生产接口：[production/SKILL.md](alpha_health_monitor/production/SKILL.md)；API 说明：[api_guide.md](alpha_health_monitor/references/api_guide.md)。

提交包中的 `common/` 提供共享依赖，和 Skill、demo、测试及 evidence 一起使用。
