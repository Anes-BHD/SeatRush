import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    // `npm run dev` against the Compose stack.
    proxy: {
      "/api/stats": "http://localhost:8080",
      "/api": "http://localhost:8000",
    },
  },
});
