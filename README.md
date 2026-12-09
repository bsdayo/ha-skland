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

每个绑定的游戏角色会注册为一个独立的 Home Assistant Service（以不可变的 UID / Role ID 命名，支持多森空岛账号与多区服并存，不受游戏改名影响），两款游戏按各自特性提供专属实体（全部复用单次详情接口响应，默认每 10 分钟轮询一次，可在选项中调整）：

### 明日方舟 / Arknights

| 实体 / Entity | 类型 / Type | 说明 / Description |
| --- | --- | --- |
| 玩家名称 / Player Name | `sensor` | 游戏内当前博士名称（属性含个人签名、头像 URL、助理干员 ID） |
| 理智 / Sanity | `sensor` | 当前理智（含本地恢复估算并保留溢出值；属性含上限、服务器值、回满时间等） |
| 理智上限 / Max Sanity | `sensor` | 当前理智上限 |
| 理智回满时间 / Sanity Full Recovery Time | `sensor` (`timestamp`) | 预计回满时间戳，HA 前端自动倒计时 |
| 日常任务 / Daily Missions | `sensor` | 每日任务活跃度（属性含最大值与完成状态） |
| 周常任务 / Weekly Missions | `sensor` | 每周任务活跃度（属性含最大值与完成状态） |
| 剿灭奖励 / Annihilation Reward | `sensor` | 本周剿灭已获取合成玉（属性含上限与完成状态） |
| 数据增补仪 / Data Supplement Instrument | `sensor` | 保全派驻数据增补仪进度（属性含上限与完成状态） |
| 数据增补条 / Data Supplement Stick | `sensor` | 保全派驻数据增补条进度（属性含上限与完成状态） |
| 保全派驻刷新时间 / Stationary Security Service Reset Time | `sensor` (`timestamp`) | 保全派驻当前周期刷新时间 |
| 无人机 / Drones | `sensor` | 当前无人机估算值（属性含上限、服务器值与回满时间） |
| 无人机回满时间 / Drones Full Recovery Time | `sensor` (`timestamp`) | 无人机预计回满时间 |
| 制造站库存 / Factory Stock | `sensor` | 制造站估算总库存（属性含满仓上限与满仓状态） |
| 贸易站订单 / Trading Post Orders | `sensor` | 贸易站已生成订单数（属性含订单上限） |
| 宿舍已恢复干员 / Dormitory Rested Operators | `sensor` | 宿舍内估算已满心情干员数（属性含宿舍总人数与全部恢复状态） |
| 疲劳干员 / Distracted Operators | `sensor` | 基建疲劳干员数量（属性含干员名称列表） |
| 公开招募就绪 / Recruitment Slots Ready | `sensor` | 可领取或空闲的公开招募槽位数（属性含完成/空闲/进行中数及完成时间） |
| 公开招募完成时间 / Recruitment Completion Time | `sensor` (`timestamp`) | 最早一个招募槽位完成时间（属性含全部完成时间） |
| 公开招募刷新次数 / Recruitment Tag Refreshes | `sensor` | 人力办公室标签刷新次数（0~3） |
| 公开招募刷新恢复时间 / Recruitment Refresh Recovery Time | `sensor` (`timestamp`) | 下一次公招标签刷新恢复时间 |
| 训练室专精完成时间 / Training Room Completion Time | `sensor` (`timestamp`) | 专精完成时间（属性含训练状态、受训干员及目标技能） |
| 会客室线索 / Reception Room Clues | `sensor` | 当前线索板收集数（0~7，属性含自有/收到/待收线索等） |
| 线索交流中 / Clue Exchange Active | `binary_sensor` | 会客室是否正在进行线索交流 |
| 线索交流结束时间 / Clue Exchange Completion Time | `sensor` (`timestamp`) | 当前线索交流预计结束时间 |
| 博士等级 / Doctor Level | `sensor` | 博士等级（属性含当前经验与升级经验） |
| 主线进度 / Main Theme Progress | `sensor` | 当前主线通关进度关卡 |
| 干员总数 / Hired Operators | `sensor` | 已雇佣干员总数 |
| 时装数量 / Outfits | `sensor` | 拥有时装总数 |
| 家具保有量 / Furniture | `sensor` | 拥有家具总数 |
| 蚀刻章数量 / Medals | `sensor` | 拥有蚀刻章总数 |
| 月卡到期时间 / Monthly Card Expiration Time | `sensor` (`timestamp`) | 月卡到期时间（未生效时为 `unknown`） |
| 入职日 / Hire Date | `sensor` (`diagnostic`) | 账号注册/入职时间 |
| 最后在线时间 / Last Online Time | `sensor` (`diagnostic`) | 游戏内最近在线时间 |
| 最后同步时间 / Last Sync | `sensor` (`diagnostic`) | 本集成最近一次成功同步时间 |

### 明日方舟：终末地 / Arknights: Endfield

| 实体 / Entity | 类型 / Type | 说明 / Description |
| --- | --- | --- |
| 玩家名称 / Player Name | `sensor` | 游戏内当前角色名称（属性含头像 URL） |
| 理智 / Sanity | `sensor` | 当前理智（保留服务器返回值，空值显示为 `unknown` 而非 `0`） |
| 理智上限 / Max Sanity | `sensor` | 当前理智上限 |
| 理智回满时间 / Sanity Full Recovery Time | `sensor` (`timestamp`) | 预计回满时间戳，HA 前端自动倒计时 |
| 每日活跃 / Daily Activity | `sensor` | 每日活跃度（属性含最大值与完成状态） |
| 每周事务 / Weekly Routine | `sensor` | 每周事务积分进度（属性含最大值与完成状态） |
| 协议通行证等级 / Protocol Pass Level | `sensor` | 协议通行证当前等级（属性含上限与完成状态） |
| 权限等阶 / Authority Level | `sensor` | 当前权限等阶（属性含经验值） |
| 探索等级 / Exploration Level | `sensor` | 当前世界探索等级 |
| 主线任务 / Main Mission | `sensor` | 当前主线任务描述（属性含任务 ID） |
| 总控中枢等级 / Control Nexus Level | `sensor` | 帝江号总控中枢等级（属性含房间数及各房间等级/人数/最近产出报告） |
| 醚质 / Aurylene | `sensor` | 全区域醚质收集总数（属性含分地区统计） |
| 储藏箱 / Storage Crates | `sensor` | 全区域储藏箱收集总数（属性含碎片/黑盒与分地区统计） |
| 干员数量 / Operators | `sensor` | 已拥有干员总数 |
| 武器数量 / Weapons | `sensor` | 已拥有武器总数 |
| 档案数量 / Archives | `sensor` | 已解锁档案总数 |
| 光荣之路 / Path to Glory Medals | `sensor` | 光荣之路成就/奖章总数 |
| 地区调度券 / Regional Stock Bills | `sensor` | 全地区调度券汇总（属性含上限及各地区明细） |
| 据点调度券 / Outpost Stock Bills | `sensor` | 全据点剩余可交易调度券汇总（属性含上限及各据点明细） |
| `{region} 调度券` / `{region} Stock Bills` | `sensor` (动态) | 按已解锁地区自动生成，追踪单地区调度券（属性含地区等级、收集进度） |
| `{outpost} 调度券` / `{outpost} Stock Bills` | `sensor` (动态) | 按已解锁据点自动生成，追踪单据点调度券（属性含据点等级、升级经验、联络官） |
| 苏醒日 / Awakening Date | `sensor` (`diagnostic`) | 账号创建/苏醒时间 |
| 最后登录时间 / Last Login Time | `sensor` (`diagnostic`) | 游戏内最近登录时间 |
| 游戏存档时间 / Game Save Time | `sensor` (`diagnostic`) | 游戏端最近一次数据保存时间 |
| 最后同步时间 / Last Sync | `sensor` (`diagnostic`) | 本集成最近一次成功同步时间 |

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
