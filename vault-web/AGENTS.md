# vault-web AGENTS

运营前端（Vue 3 + Vite `:5174`）。只调 `vault` HTTP，禁止直连百炼 / brain SSE。

```bash
make run-vault-web
```

鉴权：本地存 `X-Vault-Token`，默认与 `VAULT_ADMIN_TOKEN` 一致。
