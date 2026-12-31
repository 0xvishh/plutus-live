import { render, screen } from "@testing-library/react";
import { PortfolioPreview } from "../PortfolioPreview";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (_k: string, o?: { defaultValue?: string }) => o?.defaultValue ?? _k }),
}));

describe("PortfolioPreview", () => {
  // The whole point of the preview is that it cannot be mistaken for data.
  // A zero is a claim about the account ("you hold nothing"); an em dash is
  // an absence ("we have not looked yet"). Only the second is true pre-login,
  // and on a page about someone's money that difference is the feature.
  it("never renders a numeral — every slot is an em dash, not a zero", () => {
    const { container } = render(<PortfolioPreview />);
    const text = container.textContent ?? "";

    expect(text).toContain("—");
    // No digits anywhere: no 0, no 0.00, no $0, no 0%.
    expect(text).not.toMatch(/\d/);
  });

  it("is hidden from assistive tech so a screen reader hears the setup steps, not a table of dashes", () => {
    render(<PortfolioPreview />);
    expect(screen.getByTestId("portfolio-preview")).toHaveAttribute("aria-hidden", "true");
  });

  it("is inert — nothing in the preview can be clicked or focused", () => {
    render(<PortfolioPreview />);
    const preview = screen.getByTestId("portfolio-preview");
    expect(preview).toHaveClass("pointer-events-none");
    expect(preview.querySelectorAll("button, a, input")).toHaveLength(0);
  });

  it("names the analyses that make connecting worthwhile", () => {
    render(<PortfolioPreview />);
    expect(screen.getByText("Sector exposure")).toBeInTheDocument();
    expect(screen.getByText("Averaging down")).toBeInTheDocument();
  });
});
