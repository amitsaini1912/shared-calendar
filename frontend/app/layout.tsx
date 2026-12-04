import "./globals.css";
import Providers from "./providers";

export const metadata = { title: "Shared Team Calendar", description: "Multi-user shared Google Calendar with conflict detection" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
