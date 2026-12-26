import argparse
import os


def parse_args():
    parser = argparse.ArgumentParser(description="WZU Srun 校园网认证登录脚本")
    parser.add_argument(
        "--username",
        type=str,
        default=os.environ.get("SRUN_USERNAME", ""),
        help="校园网账号（也可通过环境变量 SRUN_USERNAME 指定）",
    )
    parser.add_argument(
        "--passwd",
        type=str,
        default=os.environ.get("SRUN_PASSWORD", ""),
        help="校园网密码（也可通过环境变量 SRUN_PASSWORD 指定）",
    )
    parser.add_argument(
        "--login_host",
        type=str,
        default=os.environ.get("SRUN_HOST", "https://newauth.wzu.edu.cn"),
        help="认证入口地址（默认: https://newauth.wzu.edu.cn；传旧地址如 192.168.16.66 也会自动跟随跳转）",
    )
    parser.add_argument(
        "--ip",
        type=str,
        default="",
        help="本机局域网 IP（留空则自动从认证网关获取）",
    )
    parser.add_argument(
        "--ac_id",
        type=str,
        default="",
        help="认证 AC ID（留空则自动从登录页获取，默认回退为 11）",
    )
    parser.add_argument(
        "--product_id",
        type=str,
        default=os.environ.get("SRUN_PRODUCT_ID", ""),
        help="多产品账号指定产品 ID（留空则单产品自动选择、多产品交互选择；也可通过环境变量 SRUN_PRODUCT_ID 指定）",
    )
    parser.add_argument(
        "--skip_product_precheck",
        action="store_true",
        help="跳过登录前产品预检与排序步骤（/v1/precheck_account）",
    )
    parser.add_argument(
        "--captcha_file",
        type=str,
        default="captcha.png",
        help="需要图形验证码时保存图片的路径（默认: captcha.png）",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="即使当前已在线也强制重新发起登录请求",
    )
    parser.add_argument(
        "--use_proxy",
        action="store_true",
        help="允许使用系统/环境变量中的 HTTP 代理（默认直连校园网认证网关）",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="忽略 HTTPS 证书校验（仅在使用自签名证书或 IP 直连 HTTPS 时需要）",
    )
    parser.add_argument(
        "--skip_204",
        action="store_true",
        help="跳过 204 外网连通性检测，仅通过网关 rad_user_info 判断在线状态",
    )
    parser.add_argument(
        "--probe_timeout",
        type=float,
        default=3.0,
        help="单个 204 探测地址的超时时间（秒，默认: 3.0）",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="开启守护模式，持续使用 204 检测网络并在断线时自动重连",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=30,
        help="守护模式下的检测间隔（秒，默认: 30）",
    )
    return parser.parse_args()

