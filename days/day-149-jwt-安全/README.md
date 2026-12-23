# Day 149 — JWT 安全：结构、签名与攻击面

> 阶段：Phase 7 — 进阶与性能优化 · 主题：实战认证安全
>
> 前置知识：Day 147 哈希/HMAC，Day 148 对称与非对称加密。今天把密码学
> 知识落到一个你每天都在用的东西上——**JWT（JSON Web Token）**。
> 几乎所有现代 Web / 微服务 / 移动端的登录态都在用它。它看起来只是
> 一小段 Base64 字符串，但里面藏着的坑多到能写一本书。

---

## 一、概念解释

### 1.1 JWT 是什么

**定义**：JWT（JSON Web Token，读作 "jot"）是一个**开放标准（RFC 7519）**，
它把一组"声明（claims）"编码成一个**紧凑的、URL 安全的、可签名/可加密**的
字符串，用来在双方之间安全地传递信息。

关键词逐个拆开：

| 词 | 含义 |
|---|---|
| JSON | 载荷（payload）本质是一段 JSON 对象 |
| Web | 设计上适合放在 HTTP Header / URL / Cookie 里传输 |
| Token | 它是一次"凭证"，不是会话本身；服务器不用保存它（无状态） |

**为什么发明它？** 传统 Session 方案里，服务器要在内存/数据库里存一份
`session_id → 用户信息` 的映射。当服务从 1 台扩到 100 台，你必须做
**会话共享**（Redis、sticky session……），否则用户请求飘到另一台机器就掉线。
JWT 的思路是：**把用户信息本身放进 token，用签名保证它没被篡改**，服务器
拿到 token 验签即可，不需要查任何存储 —— 这就是**无状态认证**。

**代价是什么？** 无状态不是白来的：

- **无法主动失效**：签发出去的 token 在过期前一直有效，除非引入黑名单
  （那又不无状态了）。所以 JWT 的有效期通常很短（5~30 分钟）。
- **体积大**：Base64 后的 token 通常 200~800 字节，比 `session_id=abc123` 大得多，
  每个请求都要带上。
- **信息是"明文"的**：JWT 的签名只保证**完整性**，不保证**机密性**。
  任何人 Base64 解码就能看到 payload —— 里面**绝对不能放密码、身份证号**。

---

### 1.2 JWT 的三段结构

一个 JWT 是三个 Base64URL 片段用 `.` 连接：

```
eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9 . eyJzdWIiOiIxMjMiLCJuYW1lIjoi5LiJIn0 . dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk
└──────────── Header ────────────┘   └──────────── Payload ────────────┘   └──────────── Signature ────────────┘
```

#### ① Header（头部）

```json
{
  "alg": "HS256",
  "typ": "JWT"
}
```

- `alg`：**签名算法**，是整份 token 最关键、也是被攻击最多的字段。
  常见值：`HS256/384/512`（HMAC + SHA）、`RS256/384/512`（RSA）、
  `ES256/384/512`（ECDSA）、`PS256`（RSA-PSS），以及危险的 `none`。
- `typ`：类型，固定 `JWT`（可选但有约定）。
- `kid`：**密钥 ID**，告诉验证方用哪把密钥验签（多密钥轮换时用），
  ⚠️ 这也是攻击入口之一（见 2.4）。
- `jku` / `x5u`：指向密钥集合的 URL，⚠️ **极度危险**，绝不能盲信。

#### ② Payload（载荷）

一组 **claims（声明）**，分三类：

**注册声明（Registered Claims）——RFC 定义的"标准字段"：**

| 字段 | 全称 | 含义 | 类型 |
|---|---|---|---|
| `iss` | Issuer | 签发者 | String |
| `sub` | Subject | 主体（通常是用户 ID） | String |
| `aud` | Audience | 预期接收方 | String / Array |
| `exp` | Expiration Time | 过期时间（Unix 秒） | NumericDate |
| `nbf` | Not Before | 生效时间，早于此时间不可用 | NumericDate |
| `iat` | Issued At | 签发时间 | NumericDate |
| `jti` | JWT ID | 唯一 ID，用于防重放/黑名单 | String |

**公共声明（Public Claims）**：注册在 IANA 或用了防冲突命名空间的字段。
**私有声明（Private Claims）**：你和业务约定的字段，如 `role`、`tenant_id`。

```json
{
  "sub": "10086",
  "iss": "https://auth.example.com",
  "aud": "api.example.com",
  "exp": 1757558400,
  "iat": 1757554800,
  "jti": "a1b2c3d4",
  "role": "admin"
}
```

⚠️ **`exp`/`nbf`/`iat` 用的是 Unix 时间戳（秒），不是毫秒**。写成毫秒会
导致 token 有效期变成 5 万年 —— 这是真实出现过的生产事故。

#### ③ Signature（签名）

签名算法的骨架（HMAC 版本）：

```
HMAC-SHA256(
    base64url(header) + "." + base64url(payload),
    secret_key
)
```

用 RSA/ECDSA 时是：

```
RSASSA-PKCS1-v1_5(
    SHA256(base64url(header) + "." + base64url(payload)),
    private_key
)
```

**为什么要签名？** 因为 Header 和 Payload 只是 Base64**编码**（不是加密！），
任何人都能把 `"role":"user"` 改成 `"role":"admin"` 再重新编码。签名的
作用是：**验证方用密钥重新算一遍签名，对得上才说明这段内容自签发后没被
改过**。这就是 JWT 的全部安全根基。

**Base64URL vs Base64**：JWT 用的是 URL 安全变体 —— 把 `+` 换成 `-`、
`/` 换成 `_`，并且**去掉末尾的 `=` 填充**。这样 token 能安全地放进 URL
和 HTTP Header 里，不会因为 `+` `/` `=` 被转义或截断。

### 1.3 JWT ≠ JWE

初学最常见的混淆：**JWS 与 JWE 是两件事**。

| | JWS（签名） | JWE（加密） |
|---|---|---|
| 保证 | 完整性 + 来源 | 机密性 + 完整性 |
| 段数 | **3 段** | **5 段** |
| payload | Base64 明文，谁都能读 | 密文，需密钥才能读 |
| 典型头 | `alg: HS256` | `alg: RSA-OAEP`, `enc: A256GCM` |
| 日常说的"JWT" | 99% 指这个 | 少见 |

所以看到 `xxx.yyy.zzz.aaa.bbb`（5 段）才是加密 JWT。日常的 3 段 JWT
**payload 是公开可读的**，别往里塞秘密。

---

## 二、原理深入：签名、验证与算法选择

### 2.1 HMAC（HS256）到底怎么算的

HMAC 的核心思想是**双层哈希**，防止长度扩展攻击：

```
HMAC(K, m) = H( (K ⊕ opad) || H( (K ⊕ ipad) || m ) )

其中 ipad = 0x36 重复到分组长度，opad = 0x5c 重复到分组长度
```

- **第一层**：把密钥与明文混在一起做哈希，产生"内部摘要"。
- **第二层**：再用密钥对内部摘要做一次哈希，产生最终 MAC。

**为什么不能直接 `SHA256(key + msg)`？** 因为 SHA-256 是 Merkle–Damgård
结构，攻击者知道 `SHA256(k||m)` 后，可以在不知道 `k` 的情况下接力算出
`SHA256(k||m||padding||extra)` —— 这就是著名的**长度扩展攻击**。HMAC 的
双层设计把这个可能性堵死了。

**HS256 的安全前提**：密钥必须有**足够的熵**。`secret`、`123456`、
`company2024` 这类弱密钥，配合 JWT 常见的高频词表，几秒钟就能被爆破。
RFC 7518 要求 HS256 密钥**至少 256 bit（32 字节）的随机熵**。

### 2.2 RSA（RS256）验证流程

非对称签名解决了"验证方不该拿到签名密钥"的问题：

```
签发方（Auth Server）                    验证方（API Server）
     ┌──────────┐                            ┌──────────┐
     │ 私钥(sec)│                            │ 公钥(pub)│
     └────┬─────┘                            └────┬─────┘
   sign(header.payload)                         verify(header.payload, sig)
          │                                          │
          ▼                                          ▼
      signature ────── 网络上传输 ─────────────►  通过? → 信任
```

- **HS256**：签发方 = 验证方，共享一把密钥。适合单体应用。
- **RS256/ES256**：只有授权服务器有私钥，其他服务只持公钥。适合微服务、
  第三方登录（Google 的公钥是公开的，谁都能验，但只有 Google 能签）。
- **ES256**：256 bit 密钥 ≈ 3072 bit RSA 的安全强度，签名更短、速度更快，
  现代系统首选。

**选型口诀**：多方验证用非对称（RS/ES/PS），单方自用可 HMAC（HS），
**永远不要用 none**。

### 2.3 验证方必须检查的 6 件事

一个**正确**的 JWT 验证不是"签名对就放行"，而是逐项校验：

| # | 检查项 | 不检查的后果 |
|---|---|---|
| 1 | **签名**（用 Header 里声明的算法，但算法必须来自服务端白名单） | 伪造 token |
| 2 | **`alg` 在白名单内** | `alg:none` / HS-RS 混淆攻击 |
| 3 | **`exp`** 未过期（并允许少量 clock skew，如 30s） | 永久有效 token |
| 4 | **`nbf`** 已生效 | 提前使用 |
| 5 | **`iss`** 等于可信签发者 | 拿别家签的 token 登录 |
| 6 | **`aud`** 包含自己 | **跨服务 token 混用**：给 A 服务的 token 拿去调 B 服务 |

第 6 条最容易被忽略：如果 A 服务和 B 服务共用一把密钥/同一签发者，
而双方都不校验 `aud`，那**低权限服务签发的 token 就能直接访问高权限服务**。

**为什么 `exp` 要允许 clock skew？** 分布式系统各机器时钟有毫秒到秒级
漂移，不允许偏差会偶发地"刚签发就过期"。

### 2.4 攻击面全景

JWT 的经典攻击分两大类：**算法类**和**密钥/实现类**。

```
                    ┌─────────────────────────────┐
                    │        JWT 攻击面            │
                    └──────────────┬──────────────┘
        ┌──────────────────────┐   │   ┌──────────────────────┐
        │      算法类攻击       │   │   │     密钥 / 实现类      │
        ├──────────────────────┤   │   ├──────────────────────┤
        │ alg=none             │   │   │ 弱密钥爆破 (HS256)     │
        │ HS/RS 算法混淆        │   │   │ kid 路径穿越 / SQLi    │
        │ 弱算法降级 (HS256)    │   │   │ jku/x5u 密钥注入       │
        └──────────────────────┘   │   │ 库实现漏洞 (CVE)       │
                                   │   │ payload 里藏敏感数据    │
                                   │   │ 无 exp / 超长有效期     │
                                   └──────────────────────┘
```

#### 攻击 1：`alg: none`

最古老的 JWT 漏洞。攻击者把 Header 改成 `{"alg":"none","typ":"JWT"}`，
删掉签名段（保留末尾的点），构造 `header.payload.`。如果服务端库在
`alg` 为 `none` 时**跳过验签**，攻击者就能伪造任意身份。

**根因**：库的"宽容"设计 + 应用没指定允许的算法。
**防护**：验证时**显式指定** `algorithms=["HS256"]`，并把 `none` 列入
黑名单。现代 PyJWT 默认会拒绝 `none`，除非你传 `options={"verify_signature": False}`。

#### 攻击 2：HS/RS 算法混淆（Algorithm Confusion）

前提：服务端用 **RS256**（公钥公开可得），但验证代码写成"按 Header 里的
`alg` 动态选择算法"。攻击者把 Header 改成 `{"alg":"HS256"}`，然后用
**服务端公开的 RSA 公钥字符串**当作 HMAC 密钥重新签名。

```
服务端预期：  RS256 验证 → 用公钥验签
攻击者构造：  HS256 签名 → 密钥 = 公钥文本（人人可得！）
服务端 bug：  看到 alg=HS256 → 拿"公钥"当 HMAC 密钥 → 验签通过 ✅ 伪造成功
```

**根因**：信任了攻击者可控的 Header 字段来决定"用什么算法验证"。
**防护**：**算法必须由服务端配置决定，绝不能来自 token**。
PyJWT 要求显式传 `algorithms=["RS256"]` 正是为此。

#### 攻击 3：弱密钥爆破

如果服务端用 HS256 且密钥是弱口令，攻击者可以**离线**爆破：本地拿
token + 候选密钥字典算出签名对比即可，完全不需要访问服务器。

```python
for candidate in wordlist:
    if jwt.encode(header_payload, candidate, algorithm="HS256") == stolen_token:
        print("密钥是", candidate)   # 几秒到几分钟
```

**防护**：密钥用 `secrets.token_bytes(32)` 或 KMS 生成/托管，
定期轮换；用强随机密钥后爆破在计算上不可行。

#### 攻击 4：`kid` 注入

`kid` 用来标识用哪把密钥，实现不当会变成漏洞：

- **路径穿越**：`kid=../../../../dev/null` → 读到空文件 → HMAC 密钥为空 → 可伪造。
- **SQL 注入**：`kid=' UNION SELECT 'attacker_key'--` → 密钥变成攻击者已知值。
- **命令注入**：`kid` 拼进 shell 命令。

**防护**：`kid` **绝不可直接用作文件路径或 SQL**，必须映射到服务端
预置的密钥表。

#### 攻击 5：`jku` / `x5u` 密钥注入

Header 里 `jku` 指向 JWKS（JSON Web Key Set）地址。若服务端盲信，
攻击者把 `jku` 指向自己的服务器，放上自己的公钥，用自己的私钥签名 —— 验证通过。

**防护**：`jku`/`x5u` 必须在**服务端白名单**内，绝不取用户可控 URL。

#### 攻击 6：payload 泄密

payload 只是 Base64，**不是加密**。把手机号、身份证、内部 IP 放进去，
等于明文广播。

**防护**：payload 只放**非敏感**标识（`sub`、`jti`、`role`）；敏感数据
服务端按 `sub` 查库；确需放入则改用 JWE。

---

## 三、定义与使用方法（API 速查）

### 3.1 PyJWT 核心 API

安装：`pip install pyjwt`（要 RS256/ES256 再加 `pip install cryptography`）。

| 函数 | 签名 | 说明 |
|---|---|---|
| `jwt.encode` | `(payload, key, algorithm="HS256", headers=None)` → `str` | 签发 token。PyJWT ≥2.0 返回 `str`，不再是 `bytes` |
| `jwt.decode` | `(jwt, key, algorithms=[...], options=None, audience=None, issuer=None, leeway=0)` | 验证 + 解码。**`algorithms` 必填** |
| `jwt.get_unverified_header` | `(jwt)` → `dict` | ⚠️ **不验签**只解 Header，仅用于取 `kid` 选密钥 |
| `jwt.decode_complete` | `(jwt, key, algorithms=[...])` → `dict` | 同时返回 `header` / `payload` / `signature` |
| `jwt.api_jwk.PyJWKClient` | `(uri).get_signing_key_from_jwt(token)` | 从 JWKS 端点按 `kid` 取公钥（内含缓存） |

**`jwt.decode` 常用参数：**

| 参数 | 作用 | 建议值 |
|---|---|---|
| `algorithms` | 允许的算法**白名单** | `["RS256"]`，绝不要传 `[header["alg"]]` |
| `audience` | 校验 `aud` | 你的服务名，如 `"api.example.com"` |
| `issuer` | 校验 `iss` | 可信签发者，如 `"https://auth.example.com"` |
| `leeway` | 允许的时钟偏移（秒） | `30` |
| `options` | 细粒度开关 | 见下 |

**`options` 常用开关：**

```python
options = {
    "verify_signature": True,      # 永远保持 True
    "verify_exp": True,            # 校验过期
    "verify_nbf": True,            # 校验生效时间
    "verify_aud": True,            # 校验受众
    "verify_iss": True,            # 校验签发者
    "require": ["exp", "iat", "sub"],  # 强制这些 claim 必须存在
}
```

`options["require"]` 是**很容易被忽略但极其重要**的一项：把 `exp`、`iss`、
`aud` 设为必填，能从根上避免"攻击者把字段删掉绕过校验"。

### 3.2 异常类型速查（按需捕获）

```
jwt.InvalidTokenError            ← 所有 JWT 异常的基类（兜底 catch 这个）
├── DecodeError                  ← token 格式/Base64 解码错误
├── InvalidSignatureError        ← 签名不匹配（最常见）
├── InvalidAlgorithmError        ← 算法不在白名单
├── ExpiredSignatureError        ← exp 已过
├── ImmatureSignatureError       ← nbf 未到
├── InvalidAudienceError         ← aud 不匹配
├── InvalidIssuerError           ← iss 不匹配
├── MissingRequiredClaimError    ← require 里要求的 claim 缺失
└── InvalidKeyError              ← 密钥类型不对（如拿 PEM 当 HMAC 密钥）
```

**注意**：`ExpiredSignatureError` 继承自 `InvalidSignatureError`，而
`InvalidSignatureError` 继承自 `InvalidTokenError`。所以捕获顺序要从具体到宽泛。
对外返回时**统一返回 401，不要泄露具体是"签名错"还是"过期"**，
否则等于给攻击者送情报。

### 3.3 算法对比与选型

| 算法 | 类型 | 密钥 | 签名长度 | 速度 | 适用场景 |
|---|---|---|---|---|---|
| `HS256` | HMAC-SHA256 | 共享密钥 | 32 B | ⚡ 最快 | 单体应用、内部服务 |
| `RS256` | RSA-PKCS1v1.5 | 私钥签/公钥验 | 256 B | 慢（验证比签名快） | 微服务、开放平台 |
| `PS256` | RSA-PSS | 私钥签/公钥验 | 256 B | 慢 | RS256 的现代化替代，抗签名伪造 |
| `ES256` | ECDSA P-256 | 私钥签/公钥验 | 64 B | 快 | **现代首选**，token 短 |
| `EdDSA` | Ed25519 | 私钥签/公钥验 | 64 B | 最快 | 新系统首选，需较新库支持 |
| `none` | 无签名 | — | 0 B | — | ❌ **永远不要用** |

选型决策：

```
需要多方验证（第三方登录 / 微服务各自验签）？
   ├─ 是 → 用非对称：EdDSA > ES256 > PS256 > RS256
   └─ 否 → 单方自用，可以 HS256，但密钥必须 ≥32B 随机
```

### 3.4 密钥与生命周期管理清单

- [ ] 密钥用 `secrets.token_bytes(32)` 或 KMS 生成，**不写进代码/git**
- [ ] 配置走环境变量或密钥管理服务（Vault / AWS KMS / 阿里云 KMS）
- [ ] 支持**双密钥并存**：换钥时新旧同时可验，过渡期后再撤旧钥
- [ ] access token 短（5~30 分钟）+ refresh token 长（7~30 天，且可撤销）
- [ ] 用 `jti` + 服务端黑名单实现"主动登出"
- [ ] 定期审计：日志里绝不打完整 token（打前 8 位 + 哈希即可）

---

## 四、实战案例：一个安全的 JWT 认证流程

### 4.1 场景说明

一个典型的 Web 应用：用户登录后拿到 **access token**（短效）和
**refresh token**（长效），访问受保护接口时带 access token，过期后用
refresh token 换新的。

```
                        ┌──────────────────────────────┐
                        │        Auth 服务              │
   ① 登录(用户名/密码)    │  ┌────────────────────────┐  │
 ───────────────────────►│  │ 验密码 → 签发双 token   │  │
                        │  └────────────────────────┘  │
   ② access(15min)        │                              │
      refresh(7d)         │                              │
 ◄───────────────────────┤                              │
                        └──────────────────────────────┘
   ③ 每次请求带 access ──►  API 服务（只持公钥，本地验签，无状态）
       签名对 + 未过期 → 放行
       已过期 → 401
   ④ 拿 refresh 换新 access ──► Auth 服务（查库校验 refresh 是否被撤销）
```

**为什么 access 要短、refresh 要长？** 这是"安全"与"体验"的折中：
access 短 → 泄露窗口小；但每次都让用户重新登录体验差 → 用 refresh 续命。
而 refresh 一旦泄露危害极大，所以它**必须可撤销**（存库 + 黑名单）。

### 4.2 关键设计点（每个都是"为什么"）

| 设计 | 为什么这么做 |
|---|---|
| access / refresh 用不同 `aud` | 防止 refresh token 被拿去当 access 用 |
| refresh 存库、可撤销 | access 无状态；refresh 必须有状态才能"登出" |
| `sub` 放用户 ID，不放用户名 | ID 稳定，用户名可改；改用户名不用重发 token |
| `role` 放 token | 免去每个请求查库拿角色，但**改角色要等 token 过期**（或加版本号） |
| 加 `jti` | 支持单 token 黑名单 / 审计追溯 |
| 加 `kid` | 密钥轮换时，验证方知道用哪把公钥 |
| 不用 `none`、算法写死白名单 | 从根上堵掉 alg 系列攻击 |
| dev/prod 密钥不同 | 防止开发环境 token 拿到生产用 |

### 4.3 核心代码骨架（安全版）

```python
import secrets
import time
import jwt

ACCESS_TTL = 15 * 60          # 15 分钟
REFRESH_TTL = 7 * 24 * 3600   # 7 天

# HS256：单方自用；生产建议换成 RS256 + 公私钥分离
ACCESS_SECRET = secrets.token_bytes(32)
REFRESH_SECRET = secrets.token_bytes(32)   # ✅ 两套密钥，互不通用


def issue_tokens(user_id: str, role: str) -> dict:
    now = int(time.time())
    common = {"sub": user_id, "iss": "https://auth.example.com", "iat": now,
              "jti": secrets.token_hex(8)}
    access = jwt.encode(
        {**common, "aud": "api.example.com", "role": role, "exp": now + ACCESS_TTL},
        ACCESS_SECRET, algorithm="HS256")
    refresh = jwt.encode(
        {**common, "aud": "auth.example.com", "exp": now + REFRESH_TTL},
        REFRESH_SECRET, algorithm="HS256")
    return {"access_token": access, "refresh_token": refresh,
            "expires_in": ACCESS_TTL, "token_type": "Bearer"}


def verify_access(token: str) -> dict:
    """API 服务的验证函数：算法白名单 + aud/iss 校验 + exp 必填"""
    return jwt.decode(
        token, ACCESS_SECRET,
        algorithms=["HS256"],                 # ✅ 白名单，绝不读 Header.alg
        audience="api.example.com",           # ✅ 防止 refresh 当 access 用
        issuer="https://auth.example.com",    # ✅ 只认自己的签发者
        leeway=30,                            # ✅ 容忍时钟漂移
        options={"require": ["exp", "iat", "sub", "aud", "iss"]},  # ✅ 必填
    )


def refresh_access(refresh_token: str, is_revoked) -> dict:
    """用 refresh 换新 access；必须先查撤销状态"""
    payload = jwt.decode(
        refresh_token, REFRESH_SECRET,
        algorithms=["HS256"],
        audience="auth.example.com",
        issuer="https://auth.example.com",
        leeway=30,
        options={"require": ["exp", "iat", "sub", "jti"]},
    )
    if is_revoked(payload["jti"]):            # ✅ refresh 必须可撤销
        raise jwt.InvalidTokenError("refresh token 已被撤销")
    return issue_tokens(payload["sub"], role="user")
```

**注意 HS256 与 RS256 的 token 不能互验**：两者的签名算法完全不同，
就算密钥碰巧相同也会失败 —— 这正是防算法混淆的最后一道物理屏障。

### 4.4 常见反模式（看到就要修）

```python
# ❌ 1. 算法来自 token
alg = jwt.get_unverified_header(token)["alg"]
jwt.decode(token, key, algorithms=[alg])

# ❌ 2. 关掉签名验证（有人为了"先解析看看"这么写，然后忘了改回来）
jwt.decode(token, key, options={"verify_signature": False})

# ❌ 3. 不做 aud 校验（多服务共用密钥时 = 横向越权）
jwt.decode(token, key, algorithms=["HS256"])

# ❌ 4. 密钥写死在代码里
SECRET = "my-super-secret-key-2026"      # 进了 git = 全世界都知道

# ❌ 5. 用 kid 直接拼路径 / SQL
open(f"/keys/{kid}").read()

# ❌ 6. 把敏感信息放 payload
jwt.encode({"phone": "138...", "password": "..."}, key, algorithm="HS256")

# ❌ 7. catch 住所有异常后放行
try:
    jwt.decode(...)
except Exception:
    pass            # 相当于没有任何验证
```

---

## 五、思考题

1. **无状态的代价**：JWT 的卖点是"服务端不存会话"，但这就带来"无法主动
   失效"的问题。请设计一个方案，既保留 JWT 的无状态优势，又能在
   用户改密码 / 被盗号时**立刻**让旧 token 失效。提示：从"密钥版本号"、
   "`jti` 黑名单的粒度"、"短 access + 可撤销 refresh"三个角度比较
   各自的召回延迟与存储成本。

**参考答案**

三个角度的本质都是"引入一点点状态，换回主动失效能力"，区别在状态的粒度和成本：

| 方案 | 做法 | 召回延迟 | 存储成本 |
|---|---|---|---|
| 密钥/令牌版本号 | payload 加 `ver`  claim；服务端为每个用户存一个"最低有效版本"整数，改密码时 +1；验签后比对 `token.ver >= 当前版本` | 立即（下一次请求就拒绝） | 每用户一个整数，可全量放进内存/Redis，极小 |
| `jti` 黑名单 | 撤销时把该 token 的 `jti` 写入黑名单（TTL 设为 token 剩余寿命），验签后查一次 | 立即 | 与"被撤销的 token 数"成正比；access 短效时黑名单很小，且到期自动清理 |
| 短 access + 可撤销 refresh | access 只活 5~15 分钟；refresh 存库可撤销，改密码时吊销 refresh | 最长 = access 的 TTL（分钟级） | 只需本来就有的 refresh 表，API 服务完全无状态 |

注意粒度差异：`jti` 黑名单擅长"踢掉某一个 token"（单设备登出）；要"让某用户**所有**旧 token 立刻失效"，逐个记 `jti` 需要知道签发过哪些 token，不如版本号方案——一个整数就废掉该用户全部历史 token（等价于"只认 `iat` 晚于改密码时刻的 token"）。

推荐组合拳：**短 access + 可撤销 refresh 打底**（保住 API 服务的无状态），再叠加**每用户版本号**这一小块可缓存状态，满足"改密码/被盗号立即失效"；单设备登出用 `jti` 黑名单补充。这样 99% 的请求只多一次内存缓存查询，无状态优势基本保留。

2. **`aud` 到底防的是什么**：假设 A 服务（权限低）和 B 服务（权限高）
   共用同一个签发者和同一把密钥，且两边都**不校验 `aud`**。请写出一个
   具体的越权攻击步骤，并说明加上 `aud` 校验后为什么攻击失败。

**参考答案**

攻击步骤（针对题设的错误配置，教学演示）：

1. 攻击者在低权限的 A 服务正常注册登录，拿到合法 token，payload 形如 `{"sub":"attacker","aud":"service-a","role":"user","exp":...}`——签名、`iss`、`exp` 全部真实有效。
2. 攻击者把这个 token 原封不动放进 `Authorization: Bearer ...`，去调高权限 B 服务的接口（比如用户管理 API）。
3. B 服务验签：密钥相同 → 签名通过；`iss` 相同 → 通过；`exp` 未过期 → 通过。因为**不校验 `aud`**，B 认为"这是自己人签发的合法用户"，放行。
4. 于是 A 服务的普通用户身份被 B 服务照单全收，攻击者获得了本不该有的 B 服务访问权——这就是**跨服务 token 混用**导致的越权。

加上 `aud` 校验后：B 服务调用 `jwt.decode(..., audience="service-b")`，发现 token 的 `aud` 是 `"service-a"`，抛出 `InvalidAudienceError`，返回 401。原理是：`aud` 把 token **绑定到指定接收方**，"签名有效"只证明"签发者可信"，不证明"这张票是发给你的"——电影票不能拿去坐飞机。

💡 提示：更彻底的做法是 A、B 连密钥都分开（各自独立的验证密钥），`aud` 是共享签发者场景下必须补上的那道锁；两者可以叠加。

3. **算法混淆的本质**：HS/RS 混淆之所以能成功，是因为验证方"用了攻击者
   可控的输入来决定验证逻辑"。请举出另外 **两个** 非 JWT 场景中
   同样"信任了输入中的元数据"而导致的漏洞（提示：反序列化、
   模板引擎、`Content-Type` 协商、XXE 的 DTD 处理都是候选）。

**参考答案**

这类漏洞的共同模式是：**数据里夹带了"该如何处理我"的指令，而处理方照单全收**。两个典型例子：

- **不安全的反序列化（pickle / Java readObject）**：序列化字节流里自带"实例化哪个类、调用哪些方法"的元信息。Python 的 `pickle.loads()` 会执行流中指定的 `__reduce__` 逻辑，攻击者构造一段恶意字节流（例如声明"调用 `os.system` 并传入命令"），服务端一反序列化就执行了攻击者的代码。这和 JWT 混淆一模一样：验证/解析逻辑被输入内容牵着走。防护：绝不对不可信数据用 pickle，改用 JSON 这类纯数据格式；Java 侧用类白名单过滤器。
- **XXE（XML 外部实体）**：XML 文档开头的 DTD 是文档"自带的解析说明书"。攻击者在上传的 XML 里写 `<!ENTITY xxe SYSTEM "file:///etc/passwd">` 并在正文引用 `&xxe;`，若解析器信任这份 DTD，就会去读服务器本地文件并回填到响应里（还可指向内网 URL 造成 SSRF）。防护：禁用 DTD 与外部实体（如 `defusedxml` 库）。

再补一个候选：**Content-Type 协商**——服务端按客户端自报的 `Content-Type` 决定用哪个解析器（报 XML 就走 XML 解析），攻击者就能把请求"切换"到有漏洞的解析路径；文件上传只看声明的 MIME 不看内容，则能把 HTML/脚本伪装成图片造成存储型 XSS。防护：解析器由服务端按接口写死，文件类型校验魔术字节。

4. **时钟与过期**：如果签发服务器比验证服务器快 10 分钟，`exp` 校验会
   出现什么现象？`leeway` 能解决到什么程度？如果服务器**慢** 10 分钟，
   又会怎样？请说明为什么"签发时钟"和"验证时钟"的漂移方向不同，
   风险是不对称的。

**参考答案**

设真实时间为 T，签发方时钟 = T+10min，验证方时钟 = T。token 的 `iat`/`nbf` = T+10min，`exp` = T+10min+TTL。

- **签发方快 10 分钟**：① 刚签发的 token 在验证方看来 `nbf`/`iat` 在未来，前 10 分钟一直报 `ImmatureSignatureError`（"刚签发就不生效"）；② 一旦被接受，`exp` 比预期晚 10 分钟才到——**实际有效期被延长了 10 分钟**，泄露后的可滥用窗口变大。这是**安全性风险**。
- **签发方慢 10 分钟**：`exp` = T-10min+TTL，验证方觉得 token **提前 10 分钟过期**；若 TTL 本来就 ≤10 分钟，token"出生即过期"，用户根本登录不上。这是**可用性风险**。

`leeway` 的作用与局限：它给 `exp`/`nbf` 校验加一个对称的宽限秒数。设 `leeway=600` 确实能消除"快 10 分钟"导致的 nbf 拒绝，但**同时也把过期宽限放宽了 10 分钟**——等于亲手把有效期又延长一截，安全风险更大。所以 leeway 只适合容忍秒级的正常漂移（建议 30~60 秒）；10 分钟级别的偏差说明 NTP 时钟同步坏了，正确做法是修时钟（chrony/ntp），而不是调大 leeway。

风险不对称的根源：时钟"快"把 token 的生命周期**向未来平移**（多活一会儿，利于攻击者）；时钟"慢"把生命周期**向过去平移**（早死，伤害正常用户）。一个伤安全、一个伤可用，方向不同后果完全不同。

5. **Base64 不是加密**：有人主张"反正 payload 只放用户 ID，不怕看"。
   但请思考：一个只含 `sub` 和 `role` 的 payload，在**统计层面**能泄露
   哪些信息？（提示：token 长度、`role` 分布、不同用户 token 可否被打包
   关联、以及"加密的 cookie 会话"与之相比的差异。）

**参考答案**

即使每个字段都"不敏感"，批量观察仍能挖出情报：

- **`role` 分布**：被动窃听者（恶意代理、被入侵的日志系统、浏览器插件）解码大量 token 后，能统计出管理员占比、哪些 `sub` 是 admin——直接得到一份**高价值目标名单**用于定向钓鱼或会话窃取；role 随时间的变化还能推断人事/组织架构变动。
- **`sub` 的可关联性**：`sub` 是稳定 ID，同一用户的所有请求都带着它。观察者可以把跨时间、跨接口的请求**打包关联**成完整行为画像（登录频率、活跃时段）；若 ID 是自增数字，还能枚举用户总量与增长速度。
- **token 长度**：就算不解码，长度也会随 payload 内容变化（role 字符串长短、claim 多少），流量分析可据此粗分类请求；admin 操作的接口路径 + token 长度模式可能被指纹化。
- **与加密 cookie 会话对比**：不透明的随机 session_id 对网络观察者**零信息**——用户是谁、什么角色，映射关系只存在服务端；而 JWT 把 claims 广播给每一个经手方（代理、日志、Referer、浏览器历史）。HTTPS 只保护传输链路，保护不了这些落地环节。

结论："不怕看"是对单条 token 而言，对**统计与关联**不成立。缓解：claims 最小化、敏感角色改由服务端按 `sub` 查库、确需携带则用 JWE 加密、日志里绝不记录完整 token。

6. **密钥轮换**：如果你要支持"每 90 天轮换一次签名密钥，且不能让已登录
   用户掉线"，请设计完整的轮换流程，说明 `kid`、验证端密钥环、
   以及新旧密钥的并存时长应该如何设置。

**参考答案**

核心思想：**先让验证方认识新钥匙，再开始用新钥匙签名，旧钥匙等所有旧 token 自然过期后再撤**。`kid`（密钥 ID）是贯穿全程的指针。

1. **准备期（第 0 天）**：生成新密钥对，分配新 `kid`（如 `key-2026-11`，绝不复用旧 ID）。把新**公钥**加入验证端密钥环（或 JWKS 端点），此时签发方仍用旧钥。等待所有验证节点拉取/缓存刷新完成——验证端应支持"遇到未知 `kid` 就主动刷新 JWKS"（带限流，防被恶意 kid 打爆）。
2. **切换期**：确认新公钥全网可见后，签发方改用新私钥签名，Header 带新 `kid`。旧 token 的 `kid` 仍指向密钥环里的旧公钥，验签照常通过——**已登录用户无感知**。
3. **并存期**：旧公钥必须保留到"用它签发的最后一个 token 过期"。时长 = **max(access TTL, refresh TTL) + 时钟偏移 + 缓存余量**。access 只有 15 分钟的话，看似并存半小时就够；但 refresh token 若也用同一把钥签且寿命 30 天，并存期就必须 ≥30 天（建议 35~45 天），或者干脆给 refresh 用独立密钥/独立轮换周期。
4. **退役期**：并存期满后从密钥环移除旧公钥、销毁旧私钥（归档审计记录）。此后旧 token 验签失败——但它们本来都已过期，无人掉线。
5. **自动化与应急**：用定时任务每 90 天跑一遍上述流程；监控验签失败率突增（说明并存期设短了）；另留一条"密钥疑似泄露"的应急通道：立即撤旧钥 + 强制全员重新认证，安全事件时可用性让路。

⚠️ 注意：两个最常见的翻车点——旧钥撤早了（长寿命 refresh 集体失效、全员掉线），以及验证端 JWKS 缓存没刷新就切换签名（未知 kid 导致大面积 401）。

---

<!-- py200-nav -->
[← Day 148](../day-148-对称与非对称加密/README.md) · [总目录](../../README.md) · [Day 150 →](../day-150-oauth2-认证安全/README.md) · [在线阅读](https://python.geek0ne.com/day-149/)
