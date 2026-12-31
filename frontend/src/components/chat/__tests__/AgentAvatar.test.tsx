import { render } from "@testing-library/react";
import { AgentAvatar } from "../AgentAvatar";

describe("AgentAvatar", () => {
  it("renders the brand mark as a decorative 20px avatar", () => {
    const { container } = render(<AgentAvatar />);
    const wrapper = container.firstElementChild;
    const mark = wrapper?.querySelector("svg");

    expect(wrapper).toHaveAttribute("aria-hidden", "true");
    expect(wrapper).toHaveClass("h-5", "w-5");
    expect(mark).toHaveClass("h-5", "w-5");
    expect(container).not.toHaveTextContent("P");
  });
});
