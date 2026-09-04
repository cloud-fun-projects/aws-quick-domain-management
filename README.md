# Aftermarket Quick MCP Server

A remote Model Context Protocol (MCP) server that bridges the aftermarket.pl domain-marketplace REST API to Amazon Quick, usable from both Quick chat and Quick Automate. It authenticates Quick inbound via OAuth 2.0 + PKCE and injects HTTP Basic authentication outbound using a shared aftermarket.pl API key pair held in AWS Secrets Manager. Built on Python 3.12 with FastMCP (stateless streamable HTTP) and hosted on AWS Bedrock AgentCore Runtime.

## Development

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```
