import { defineConfig } from "vite";
import uni from "@dcloudio/vite-plugin-uni";

// https://vitejs.dev/config/
// 本地开发 base=/；GitHub Pages 构建时用 VITE_BASE=/WUT-commute-Agent/。
export default defineConfig({
  base: process.env.VITE_BASE || "/",
  plugins: [uni()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: false,
    watch: {
      // 编辑器原子保存时可能生成临时目录，watch 到会触发 EBUSY；忽略这些噪声文件
      ignored: ["**/.*.tmpdir/**", "**/*.tmpdir/**", "**/*.tmp"],
    },
    proxy: {
      // 开发时把 /agent/* 转发到本地 agent（默认 :8000），规避 agent 未开放 CORS 的问题
      "/agent": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/agent/, ""),
        configure: (proxy) => {
          proxy.on("error", (_err: any, _req: any, res: any) => {
            if (res && !res.headersSent && typeof res.writeHead === "function") {
              res.writeHead(502, { "Content-Type": "application/json; charset=utf-8" });
              res.end(JSON.stringify({ detail: "无法连接本地 Agent（127.0.0.1:8000），请确认服务已启动" }));
            }
          });
        },
      },
      // Java 后端（docker compose 的 gateway，默认 :8080），路径原样转发到 /api/v1/*
      "/api": {
        target: "http://127.0.0.1:8080",
        changeOrigin: true,
      },
    },
  },
});
