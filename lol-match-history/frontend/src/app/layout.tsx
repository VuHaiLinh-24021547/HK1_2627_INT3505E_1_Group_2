import type { Metadata } from "next";
import Link from "next/link";
import { Swords } from "lucide-react";

import { AuthModeSelector } from "@/components/AuthModeSelector";
import "./globals.css";

export const metadata: Metadata = {
  title: "RiftReview — Lịch Sử Đấu & Phân Tích LMHT",
  description:
    "Tra cứu hồ sơ Riot ID, đồng bộ lịch sử đấu phân trang cursor và phân tích hậu trận Liên Minh Huyền Thoại.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="vi" className="dark">
      <body className="min-h-screen bg-[#0B0E11] text-[#ECEFF4] antialiased selection:bg-[#2EE5A5]/25 selection:text-[#ECEFF4]">
        <header className="border-b border-[#1E242B] bg-[#0F1317]">
          <div className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
            <Link
              href="/"
              className="flex items-center gap-2.5 text-base font-bold tracking-tight text-[#ECEFF4] transition hover:text-[#E2C078]"
            >
              <span className="flex h-8 w-8 items-center justify-center rounded-md border border-[#2B333D] bg-[#171C21] text-[#E2C078]">
                <Swords className="h-4 w-4" />
              </span>
              <span>RiftReview</span>
            </Link>

            <div className="flex items-center gap-2.5">
              <AuthModeSelector />
            </div>
          </div>
        </header>

        <main className="mx-auto max-w-7xl px-4 py-7 sm:px-6">{children}</main>
      </body>
    </html>
  );
}
