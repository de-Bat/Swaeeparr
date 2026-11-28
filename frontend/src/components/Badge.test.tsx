import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConfidenceIcon, QualityBadge, VerdictPill } from "./Badge";

describe("Badge", () => {
  it("labels quality", () => {
    render(
      <>
        <QualityBadge res="UHD" hdr />
        <QualityBadge res="HD" hdr={false} />
      </>,
    );
    expect(screen.getByText("4K HDR")).toBeInTheDocument();
    expect(screen.getByText("1080p")).toBeInTheDocument();
  });

  it("confidence icons carry aria-labels", () => {
    render(
      <>
        <ConfidenceIcon confidence="verified" />
        <ConfidenceIcon confidence="assumed" />
        <ConfidenceIcon confidence="unknown" />
      </>,
    );
    for (const l of ["verified", "assumed", "unknown"]) expect(screen.getByLabelText(l)).toBeInTheDocument();
  });

  it("verdict pill text", () => {
    render(<VerdictPill verdict="likely_remove" />);
    expect(screen.getByText("Likely remove")).toBeInTheDocument();
  });
});
