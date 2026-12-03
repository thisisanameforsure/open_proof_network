/-! Non-vacuity witness (D-4 step 7): m = -5, since 4 reaches 1 in 2 Collatz steps and 3 in 7, so a 3 = some (-5), and 5 is not 1, 3, 6 or 16. -/

theorem witness : ∃ (m : ℤ), m.natAbs ∉ ({1, 3, 6, 16} : Finset ℕ) ∧ ∃ n, 0 < n ∧ OeisA153330.a n = some m := by
  have steps : ∀ (n s : ℕ), n ≠ 0 → (OeisA153330.collatzStep^[s]) n = 1 →
      (∀ k < s, (OeisA153330.collatzStep^[k]) n ≠ 1) → OeisA153330.collatzSteps n = some s := by
    intro n s hn hs hmin
    have hex : ∃ k : ℕ, (OeisA153330.collatzStep^[k]) n = 1 := ⟨s, hs⟩
    rw [OeisA153330.collatzSteps, if_neg hn, if_pos hex]
    congr 1
    apply le_antisymm (Nat.sInf_le (show s ∈ {k : ℕ | (OeisA153330.collatzStep^[k]) n = 1} from hs))
    apply le_csInf hex
    intro k hk
    by_contra h
    exact hmin k (by omega) hk
  have h3 : OeisA153330.collatzSteps 3 = some 7 :=
    steps 3 7 (by decide) (by decide) (by decide)
  have h4 : OeisA153330.collatzSteps 4 = some 2 :=
    steps 4 2 (by decide) (by decide) (by decide)
  refine ⟨-5, by decide, 3, by norm_num, ?_⟩
  rw [OeisA153330.a, if_neg (by decide)]
  rw [show (3 : ℕ) + 1 = 4 from rfl, h4, h3]
  rfl
