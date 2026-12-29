# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| Latest  | :white_check_mark: |

## Reporting a Vulnerability

If you discover a security vulnerability in this project, please report it responsibly.

**Please do NOT open a public GitHub issue for security vulnerabilities.**

### How to Report

1. **Email**: Send details to the maintainer via the email address listed on the [GitHub profile](https://github.com/diaoyunxi)
2. **GitHub Private Vulnerability Reporting**: Use the "Report a vulnerability" button on the [Security Advisories](../../security/advisories) page (if enabled)

### What to Include

- Description of the vulnerability
- Steps to reproduce
- Potential impact
- Suggested fix (if any)

### Response Timeline

- **Acknowledgement**: Within 48 hours of receipt
- **Initial Assessment**: Within 7 days
- **Resolution**: Target within 30 days for critical/high severity issues

### Scope

The following are in scope:

- Code in the `main` branch
- Dependencies with known CVEs
- Authentication and authorization bypass
- Data leakage or information disclosure
- Remote code execution
- Denial of service

### Out of Scope

- Issues in third-party dependencies (report to the upstream project)
- Social engineering attacks
- Physical attacks
- Issues requiring physical access to the server

## Security Best Practices for Deployment

代码实际读取的环境变量只有以下四个（见 `web_search_server.py`）：

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `SEARCH_SERVER_HOST` | `127.0.0.1` | 监听地址 |
| `SEARCH_SERVER_PORT` | `18923` | 监听端口 |
| `DEEPSEEK_API_KEY` | 空 | API 密钥，为空则不校验 |
| `SEARCH_SERVER_CORS_ORIGIN` | `*` | CORS 允许的来源 |

1. **Bind to localhost**: Set `SEARCH_SERVER_HOST=127.0.0.1` unless external access is required
2. **Use API keys**: Set the `DEEPSEEK_API_KEY` environment variable for production deployments
3. **Rate limiting**: The per-minute request cap is `MAX_REQUESTS_PER_MINUTE` (30 by default) in `web_search_server.py`
4. **HTTPS**: Use a reverse proxy (Caddy, Nginx) with TLS in production
5. **Firewall**: Restrict network access to the server port
6. **Updates**: Keep dependencies up to date via Dependabot alerts

> 注意：`API_KEY`、`HOST` 这类变量名**不会被代码读取**。若按旧文档只设置
> `API_KEY`，服务会认为未配置密钥（`_check_auth()` 在密钥为空时直接放行），
> 从而在没有认证的情况下对外提供服务。
