import type { Config } from "tailwindcss";
import plugin from "tailwindcss/plugin";

/** Allow Tailwind opacity modifiers (e.g. border-primary/50) with CSS custom properties. */
function withAlpha(cssVar: string) {
  return `color-mix(in srgb, ${cssVar} calc(100% * <alpha-value>), transparent)`;
}

/** Real pointer hover only — kills sticky :hover / :active after tap on mobile. */
const CAN_HOVER = "@media (hover: hover) and (pointer: fine)";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx}"],
  future: {
    hoverOnlyWhenSupported: true,
  },
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-poppins)", "Poppins", "system-ui", "sans-serif"],
      },
      colors: {
        background: withAlpha("var(--background)"),
        foreground: withAlpha("var(--foreground)"),
        surface: withAlpha("var(--surface)"),
        "surface-hover": withAlpha("var(--surface-hover)"),
        "surface-elevated": withAlpha("var(--surface-elevated)"),
        toolbar: withAlpha("var(--toolbar)"),
        header: withAlpha("var(--header)"),
        balance: withAlpha("var(--balance)"),
        primary: withAlpha("var(--primary)"),
        "primary-hover": withAlpha("var(--primary-hover)"),
        "primary-foreground": withAlpha("var(--primary-foreground)"),
        price: withAlpha("var(--price)"),
        muted: withAlpha("var(--muted-foreground)"),
        "muted-foreground": withAlpha("var(--muted-foreground)"),
        border: withAlpha("var(--border)"),
        "border-subtle": withAlpha("var(--border-subtle)"),
        "nav-active": withAlpha("var(--nav-active)"),
        destructive: withAlpha("var(--destructive)"),
        "ping-good": withAlpha("var(--ping-good)"),
        "ping-warn": withAlpha("var(--ping-warn)"),
        ring: withAlpha("var(--ring)"),
      },
    },
  },
  darkMode: ["class", '[class~="dark"]'],
  plugins: [
    plugin(({ addVariant }) => {
      addVariant("active", `${CAN_HOVER} { &:active }`);
      addVariant("light", 'html.light &');
      addVariant("dark", 'html.dark &');
    }),
  ],
};

export default config;
