import { describe, expect, it } from "vitest";

import { formatDate, formatDateTime, formatList, formatNumber, formatTime } from "@/lib/format";
import { t } from "@/lib/i18n";

describe("times are shown in Bangkok time", () => {
  it("formats a UTC timestamp as Bangkok date and 24-hour time", () => {
    // 10:07 UTC = 17:07 in Bangkok (UTC+7, no daylight saving)
    expect(formatTime("2026-12-09T10:07:00Z")).toBe("17:07");
    expect(formatDate("2026-12-09T10:07:00Z")).toBe(new Intl.DateTimeFormat("th-TH", {
      timeZone: "Asia/Bangkok",
      day: "numeric",
      month: "short",
    }).format(new Date("2026-12-09T10:07:00Z")));
    expect(formatDateTime("2026-12-09T10:07:00Z")).toBe(
      t("common.dateTime", { date: formatDate("2026-12-09T10:07:00Z"), time: "17:07" }),
    );
  });

  it("moves to the next day after 17:00 UTC", () => {
    expect(formatTime("2026-12-09T17:30:00Z")).toBe("00:30");
    expect(formatDate("2026-12-09T17:30:00Z")).toBe(formatDate("2026-12-10T05:00:00Z"));
  });

  it("keeps microseconds and offsets the API may send", () => {
    expect(formatTime("2026-12-09T08:50:48.830643Z")).toBe("15:50");
    expect(formatTime("2026-12-09T15:50:00+07:00")).toBe("15:50");
  });

  it("shows an unreadable timestamp as it came instead of failing", () => {
    expect(formatDateTime("not a time")).toBe("not a time");
  });
});

describe("numbers", () => {
  it("rounds for display only", () => {
    expect(formatNumber(354.8)).toBe("355");
    expect(formatNumber(2.805, 2)).toBe("2.81");
    expect(formatNumber(1.9, 2)).toBe("1.9");
    expect(formatNumber(1234.5, 1)).toBe("1,234.5");
  });
});

describe("lists", () => {
  it("joins items as one phrase", () => {
    expect(formatList(["a"])).toBe("a");
    const joined = formatList(["a", "b", "c"]);
    expect(joined.startsWith("a")).toBe(true);
    expect(joined).toContain("c");
  });
});
