# WZU Srun Login

温州大学深澜 (Srun) 校园网认证登录脚本，纯 Python 实现。

## 特性

- 纯 Python 实现完整的 Srun `srun_bx1` 加密协议 (XXTEA + 自定义 Base64 + HMAC-MD5 + SHA-1)
- 仅依赖 `requests` 库，无 Node.js / execjs 依赖
- 支持命令行参数和交互式输入两种方式
- 提供 Shell 封装脚本，适用于 cron 定时登录等自动化场景

## 依赖

- Python 3.6+
- requests

## 安装

```bash
git clone https://github.com/CHENG-danyang/Srun-login.git
cd Srun-login
pip install -r requirements.txt
```

## 使用方法

### 命令行模式

```bash
# 单次检测（先做 204 外网连通性检测，断网时自动重连）
python login.py --username=学号 --passwd=密码

# 守护模式（每 30 秒用 204 检测一次，断网自动重连，失败指数退避）
python login.py --username=学号 --passwd=密码 --watch --interval=30
```

默认认证地址为 `https://newauth.wzu.edu.cn`（即使传入旧地址 `http://192.168.16.66/` 也会自动跟随 BRAS 跳转）；`--ip` 和 `--ac_id` 会自动从网关获取，多产品账号可通过 `--product_id` 指定产品；也支持环境变量 `SRUN_USERNAME`、`SRUN_PASSWORD`、`SRUN_HOST`、`SRUN_PRODUCT_ID`。

### 交互模式

不传参数，脚本会依次提示输入：

```bash
python login.py
```

### Shell 封装 (自动化 / cron)

编辑 `login.sh`，填入你的账号信息和虚拟环境路径后运行：

```bash
bash login.sh
```

## 参数说明

| 参数 | 说明 |
|------|------|
| `--username` | 校园网账号（学号，也支持环境变量 `SRUN_USERNAME`） |
| `--passwd` | 校园网密码（也支持环境变量 `SRUN_PASSWORD`） |
| `--login_host` | 认证入口地址（默认 `https://newauth.wzu.edu.cn`，也支持环境变量 `SRUN_HOST`） |
| `--ip` | 本机局域网 IP（可选，留空自动获取） |
| `--ac_id` | 认证 AC ID（可选，留空自动从页面获取，默认回退 `11`） |
| `--product_id` | 指定网络产品 ID（可选，也支持环境变量 `SRUN_PRODUCT_ID`） |
| `--skip_product_precheck` | 跳过登录前产品预检与排序步骤 |
| `--captcha_file` | 触发图形验证码时保存图片的路径（默认 `captcha.png`） |
| `--force` | 即使已在线也强制重新发起登录请求 |
| `--use_proxy` | 允许走系统/环境变量代理（默认直连网关） |
| `--insecure` | 忽略 HTTPS 证书校验 |
| `--skip_204` | 跳过 204 外网连通性检测，仅通过 `rad_user_info` 判断 |
| `--probe_timeout` | 单个 204 探测点超时时间（秒，默认 `3.0`） |
| `--watch` | 开启守护模式，持续用 204 检测并在断线时自动重连 |
| `--interval` | 守护模式检测间隔（秒，默认 `30`） |

## 项目结构

```
.
├── login.py          # 主入口，登录流程编排
├── login.sh          # Bash 封装脚本
├── args.py           # 命令行参数解析
├── encode.py         # 自定义 Base64 编码 + encodeUserInfo
├── xxtea.py          # XXTEA 加密算法
├── jQuery.py         # 模拟 jQuery callback 生成
├── md5.py            # HMAC-MD5 密码哈希
└── requirements.txt  # Python 依赖
```

## 认证流程

1. 访问认证入口（默认 `https://newauth.wzu.edu.cn`，支持自动跟随 BRAS `location.href` 和 `meta refresh` 跳转），解析 `base_url`、`ac_id` 和本机 IP，并调用 `/cgi-bin/rad_user_info` 检查是否已在线
2. 调用 `POST /v1/precheck_account` 获取账号可用产品列表（自动过滤隐藏产品 `14`、`21`），并通过 `GET /v1/srun_portal_proxy?uri=/api/v1/product/sort` 提交所选产品
3. 向 `/cgi-bin/get_challenge` 请求获取 challenge token（并自动补全 `client_ip`）
4. 调用 `/v2/srun_portal_captcha_image_info` 检查是否需要图形验证码；若需要则通过 `/v2/srun_portal_captcha_image` 保存验证码图片并提示人工输入
5. 对密码和 token 进行 HMAC-MD5 哈希，使用 XXTEA + 自定义 Base64 加密用户信息并计算 SHA-1 校验和
6. 携带参数提交至 `/cgi-bin/srun_portal` 完成登录并解析响应结果

## 注意事项

- Shell 脚本中含明文密码，请注意文件权限安全
- 本项目仅适用于温州大学深澜校园网认证系统

## 致谢

原作者：D.Y.Cheng ([dycheng.tech@outlook.com](mailto:dycheng.tech@outlook.com))

GitHub: [https://github.com/CHENG-danyang/Srun-login](https://github.com/CHENG-danyang/Srun-login)
