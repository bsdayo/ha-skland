<p align="center">
  <img src="custom_components/skland/brand/icon.png" alt="Skland" width="96" />
</p>

# Skland for Home Assistant

轻量级森空岛（Skland）Home Assistant 自定义集成，支持通过森空岛 App **二维码扫码登录**，无需外部依赖，暴露《明日方舟》与《明日方舟：终末地》的理智及相关进度实体。

A lightweight, zero-dependency Home Assistant custom integration for **Skland** (Hypergryph), authenticating via **QR code login** and exposing sanity and mission progress sensors for **Arknights** and **Arknights: Endfield**.

---

## 功能特点 / Features

- **零额外依赖 / Zero External Dependencies**：完全基于 Home Assistant 内置的 `aiohttp` 与原生 `QrCodeSelector`（`requirements: []`）。
- **扫码登录与分层凭证刷新 / QR Login & Layered Credential Refresh**：
  - 使用森空岛 App 扫描配置向导中的二维码即可完成绑定。
  - 自动处理 `cred_token` 刷新与通过通行证 `token` 重新兑换 `cred`，凭证彻底失效时触发 Home Assistant 原生重新认证流程（Reauth）。
- **双游戏支持 / Dual-Game Support**：自动发现账号下绑定的《明日方舟》与《明日方舟：终末地》角色。
- **中英文国际化 / i18n**：完整支持简体中文（`zh-Hans`）与英文（`en`）。

## 暴露的实体 / Entities

每个绑定的游戏角色会注册为一个独立的 Home Assistant Service（以不可变的 UID / Role ID 命名，支持多森空岛账号与多区服并存，不受游戏改名影响），并提供以下传感器实体（均来自同一次详情接口响应，默认每 10 分钟轮询一次，可在选项中调整）：

| 实体 / Entity | 说明 / Description |
| --- | --- |
| 理智 / Sanity | 当前理智（方舟含基于回满时间的本地恢复估算并保留溢出值；终末地保留服务器返回值，缺失时显示为 `unknown` 而非 `0`），属性中包含上限、原始值、预计回满时间、当前昵称等 |
| 理智上限 / Max Sanity | 当前角色理智上限 |
| 理智预计回满时间 / Full Recovery Time | `timestamp` 实体，Home Assistant 前端可直接显示倒计时 |
| 日常进度 / Daily Progress | 每日任务活跃度（属性中含最大值与完成状态） |
| 周常进度 / Weekly Progress | 每周事务进度（属性中含最大值与完成状态） |
| 最后同步时间 / Last Sync | 诊断实体，记录该角色最近一次成功同步的时间 |

---

## 安装 / Installation

### 通过 HACS 安装 / Via HACS

1. 在 Home Assistant 中打开 **HACS**。
2. 点击右上角菜单 → **自定义存储库 / Custom repositories**。
3. 填入本仓库地址 `https://github.com/bsdayo/ha-skland`，类别选择 **集成 / Integration**，点击添加。
4. 在 HACS 中搜索 **Skland** 并下载。
5. 重启 Home Assistant。

### 手动安装 / Manual Installation

将本仓库中的 `custom_components/skland` 目录复制到 Home Assistant 配置目录下的 `custom_components/skland`，然后重启 Home Assistant。

---

## 配置步骤 / Setup

1. 进入 **设置 → 设备与服务 → 添加集成 / Settings → Devices & Services → Add Integration**。
2. 搜索并选择 **Skland**。
3. 打开手机上的 **森空岛 App** 扫描界面中的二维码并点击确认登录。
4. 返回 Home Assistant 点击 **提交 / Submit** 即可完成配置。
   - 如二维码已过期，勾选「重新生成二维码 / Generate a new QR code」提交，或直接提交触发自动刷新。
5. 如后续在森空岛中绑定了新角色（例如新增终末地角色），在集成页面点击 **重新加载 / Reload** 即可自动发现。

---

## 致谢 / Acknowledgements

协议、签名与双游戏数据结构参考了 [FrostN0v0/nonebot-plugin-skland](https://github.com/FrostN0v0/nonebot-plugin-skland)（MIT License）。本项目与鹰角网络及森空岛无官方关联。
