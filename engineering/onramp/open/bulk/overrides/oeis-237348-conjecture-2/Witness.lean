/-! Non-vacuity witness (D-4 step 7): d = 0 and n = 3 exceed the threshold 2. -/

theorem witness : ∃ (d : Fin 10) (n : ℕ), ![2, 11, 4, 15, 31, 4, 2, 77, 4, 7] d < n := ⟨0, 3, by decide⟩
