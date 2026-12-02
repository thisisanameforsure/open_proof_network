/-! Non-vacuity witness (D-4 step 7): n k = 2^k is lacunary with ratio 3/2 < 2, and f = 0 is in L² with integral 0. -/

theorem witness : ∃ (n : ℕ → ℕ) (f : ℝ → ℝ), IsLacunary n ∧
    MemLp f 2 (volume.restrict (Icc (0 : ℝ) 1)) ∧ ∫ x in (0 : ℝ)..1, f x = 0 :=
  ⟨fun k => 2 ^ k, 0,
    ⟨3 / 2, by norm_num, Filter.Eventually.of_forall fun k => by
      show (3 / 2 : ℝ) * ((2 ^ k : ℕ) : ℝ) < ((2 ^ (k + 1) : ℕ) : ℝ)
      push_cast
      rw [pow_succ]
      have := pow_pos (two_pos : (0 : ℝ) < 2) k
      linarith⟩,
    MemLp.zero, by simp⟩
