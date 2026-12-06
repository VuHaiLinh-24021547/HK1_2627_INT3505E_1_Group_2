import { Suspense } from "react";
import { Loader2 } from "lucide-react";

import { MatchHistoryApp } from "@/components/MatchHistoryApp";

export default function HomePage() {
  return (
    <Suspense
      fallback={
        <div className="flex items-center justify-center gap-2 py-20 text-sm text-slate-400">
          <Loader2 className="h-5 w-5 animate-spin text-sky-400" />
          Đang khởi tạo giao diện RiftReview...
        </div>
      }
    >
      <MatchHistoryApp />
    </Suspense>
  );
}
