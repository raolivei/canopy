import React, { useState } from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { axe, toHaveNoViolations } from "jest-axe";

import { ConfirmModal, Modal } from "@/components/ui/Modal";

expect.extend(toHaveNoViolations);

/** Passes a new onClose on every render, like most pages do. */
function Harness() {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Open
      </button>
      <Modal isOpen={open} onClose={() => setOpen(false)} title="Edit note" description="Visible to you only">
        <label>
          Note
          <input value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        <button type="button">Save</button>
      </Modal>
    </>
  );
}

describe("Modal", () => {
  it("moves focus in, keeps Tab inside, and returns focus to the opener", () => {
    render(<Harness />);
    const opener = screen.getByRole("button", { name: "Open" });
    opener.focus();
    fireEvent.click(opener);

    const dialog = screen.getByRole("dialog", { name: "Edit note" });
    expect(dialog).toHaveFocus();
    expect(dialog).toHaveAccessibleDescription("Visible to you only");

    const close = within(dialog).getByRole("button", { name: "Close" });
    const save = within(dialog).getByRole("button", { name: "Save" });
    save.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(close).toHaveFocus();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(save).toHaveFocus();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it("leaves focus in the field being typed in when the parent re-renders", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    const input = screen.getByLabelText("Note");
    input.focus();
    fireEvent.change(input, { target: { value: "abc" } });
    expect(input).toHaveValue("abc");
    expect(input).toHaveFocus();
  });

  it("gives each open dialog its own label", () => {
    render(
      <>
        <Modal isOpen onClose={jest.fn()} title="First" />
        <Modal isOpen onClose={jest.fn()} title="Second" />
      </>,
    );
    expect(screen.getByRole("dialog", { name: "First" })).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Second" })).toBeInTheDocument();
  });
});

describe("ConfirmModal", () => {
  it("shows what the action affects and confirms once", async () => {
    const onConfirm = jest.fn();
    render(
      <ConfirmModal
        isOpen
        onClose={jest.fn()}
        onConfirm={onConfirm}
        title="Delete this budget?"
        description="It will be hidden from your budgets."
        confirmText="Delete"
        variant="danger"
      >
        <p>3 category limits</p>
      </ConfirmModal>,
    );
    const dialog = screen.getByRole("dialog", { name: "Delete this budget?" });
    expect(within(dialog).getByText("3 category limits")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(await axe(document.body)).toHaveNoViolations();
  });
});
