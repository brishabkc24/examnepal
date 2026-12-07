/** A password box with an eye button that shows what was typed, and hides it again. */

import { useState } from "react";
import type { InputHTMLAttributes } from "react";

import { EyeIcon, EyeOffIcon } from "./Icons";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "className">;

export function PasswordInput(props: Props) {
  const [shown, setShown] = useState(false);
  return (
    <div className="reveal">
      <input {...props} className="input" type={shown ? "text" : "password"} autoCapitalize="none" autoCorrect="off" spellCheck={false} />
      <button
        type="button"
        className="reveal__eye"
        aria-label={shown ? "Hide password" : "Show password"}
        aria-pressed={shown}
        aria-controls={props.id}
        title={shown ? "Hide password" : "Show password"}
        onClick={() => setShown(!shown)}
      >
        {shown ? <EyeOffIcon /> : <EyeIcon />}
      </button>
    </div>
  );
}
