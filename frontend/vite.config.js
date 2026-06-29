import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: path.resolve(__dirname, "../web/static/finops-chat"),
    emptyOutDir: true,
    rollupOptions: {
      input: path.resolve(__dirname, "src/main.jsx"),
      output: {
        entryFileNames: "finops-chat.js",
        chunkFileNames: "finops-chat-[name].js",
        assetFileNames: "finops-chat.[ext]",
      },
    },
  },
});
