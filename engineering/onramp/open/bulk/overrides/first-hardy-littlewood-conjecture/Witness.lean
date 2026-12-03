/-! Non-vacuity witness (D-4 step 7): k = 0 and m = 0; the statement has no hypothesis. -/

theorem witness : ∃ (k : ℕ) (m : Fin k.succ → ℕ), True := ⟨0, fun _ => 0, trivial⟩
