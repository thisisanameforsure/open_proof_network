/-! Non-vacuity witness (D-4 step 7): d₁ = d₂ = 0 are divisible by 6. -/

theorem witness : ∃ (d₁ : ℤ) (d₂ : ℤ), 6 ∣ d₁ ∧ 6 ∣ d₂ := ⟨0, 0, dvd_zero 6, dvd_zero 6⟩
