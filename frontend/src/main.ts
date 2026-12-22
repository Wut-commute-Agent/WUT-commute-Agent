import { createSSRApp } from "vue";
import App from "./App.vue";

import "@fontsource/rajdhani/500.css";
import "@fontsource/rajdhani/600.css";
import "@fontsource/rajdhani/700.css";

// #ifdef H5
import "leaflet/dist/leaflet.css";
// #endif

export function createApp() {
  const app = createSSRApp(App);
  return {
    app,
  };
}
