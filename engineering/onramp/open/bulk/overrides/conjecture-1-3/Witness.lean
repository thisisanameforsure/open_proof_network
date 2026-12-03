/-! Non-vacuity witness (D-4 step 7): p = 2, q = 3 (log 2 / log 3 is irrational, since 2^b = 3^a has no solution with b ≥ 1) and Haar measure on the circle: a probability measure, atomless (a finite cover by balls of measure below μ(A) splits any set of positive measure), and preserved by x ↦ 2x and x ↦ 3x (`AddCircle.ergodic_nsmul`). -/

theorem witness : ∃ (p : ℕ) (q : ℕ) (μ : Measure 𝕋),
  (2 : ℕ) ≤ p ∧
    (2 : ℕ) ≤ q ∧
      p.MultiplicativelyIndependent q ∧
        IsProbabilityMeasure μ ∧
          MeasureTheory.IsAtomLess μ ∧ MeasurePreserving (Tn p) μ μ ∧ MeasurePreserving (Tn q) μ μ := by
  have hmi : Nat.MultiplicativelyIndependent 2 3 := by
    unfold Nat.MultiplicativelyIndependent
    rintro ⟨q, hq⟩
    push_cast at hq
    have h2 : (0:ℝ) < Real.log 2 := Real.log_pos (by norm_num)
    have h3 : (0:ℝ) < Real.log 3 := Real.log_pos (by norm_num)
    have h3' : Real.log 3 ≠ 0 := h3.ne'
    have hl : Real.log 2 = (q:ℝ) * Real.log 3 := by
      rw [hq]; field_simp
    have hqpos : (0:ℝ) < q := by rw [hq]; exact div_pos h2 h3
    have hnum : 0 < q.num := Rat.num_pos.mpr (by exact_mod_cast hqpos)
    have hd : (q.den:ℝ) ≠ 0 := by exact_mod_cast q.den_nz
    have key : (q.den : ℝ) * Real.log 2 = (q.num : ℝ) * Real.log 3 := by
      rw [hl, Rat.cast_def q]
      first
      | (field_simp; done)
      | (field_simp; ring)
    have hm : ((q.num.toNat : ℕ) : ℝ) = (q.num : ℝ) := by
      exact_mod_cast Int.toNat_of_nonneg hnum.le
    rw [← hm] at key
    have he : Real.log ((2:ℝ) ^ q.den) = Real.log ((3:ℝ) ^ q.num.toNat) := by
      rw [Real.log_pow, Real.log_pow]; exact key
    have hp : (2:ℝ) ^ q.den = (3:ℝ) ^ q.num.toNat := by
      have := congrArg Real.exp he
      rwa [Real.exp_log (by positivity), Real.exp_log (by positivity)] at this
    have hn : (2:ℕ) ^ q.den = 3 ^ q.num.toNat := by exact_mod_cast hp
    have h23 : 2 ∣ 3 ^ q.num.toNat := by rw [← hn]; exact dvd_pow_self 2 q.den_nz
    have := Nat.Prime.dvd_of_dvd_pow Nat.prime_two h23
    omega
  have hprob : IsProbabilityMeasure (volume : Measure 𝕋) := by
    first
    | exact inferInstance
    | exact ⟨UnitAddCircle.measure_univ⟩
    | exact ⟨by simp [AddCircle.measure_univ]⟩
  have hal : MeasureTheory.IsAtomLess (volume : Measure 𝕋) := by
    refine ⟨fun A hA hat => ?_⟩
    obtain ⟨hpos, hB⟩ := hat
    obtain ⟨r, -, hr0, hrA⟩ := ENNReal.lt_iff_exists_real_btwn.mp hpos
    have hr : 0 < r := ENNReal.ofReal_pos.mp hr0
    have hcover : ∃ t ⊆ (Set.univ : Set 𝕋), t.Finite ∧ Set.univ ⊆ ⋃ x ∈ t, Metric.ball x (r/2) := by
      first
      | exact finite_cover_balls_of_compact isCompact_univ (half_pos hr)
      | exact isCompact_univ.finite_cover_balls (half_pos hr)
    obtain ⟨t, -, htf, hcov⟩ := hcover
    have hsmall : ∀ x ∈ t, volume (A ∩ Metric.ball x (r/2)) = 0 := by
      intro x _
      have hle : volume (A ∩ Metric.ball x (r/2)) < volume A := by
        calc volume (A ∩ Metric.ball x (r/2)) ≤ volume (Metric.closedBall x (r/2)) :=
              measure_mono (Set.inter_subset_right.trans Metric.ball_subset_closedBall)
          _ = ENNReal.ofReal (min 1 (2 * (r/2))) := AddCircle.volume_closedBall 1 (r/2)
          _ ≤ ENNReal.ofReal r := ENNReal.ofReal_le_ofReal (by
                rw [show 2 * (r/2) = r by ring]; exact min_le_right _ _)
          _ < volume A := hrA
      rcases hB _ Set.inter_subset_left (hA.inter measurableSet_ball) with h | h
      · exact h
      · exact absurd h hle.ne
    have h0 : volume A = 0 := by
      apply measure_mono_null (t := ⋃ x ∈ t, A ∩ Metric.ball x (r/2))
      · intro a ha
        have := hcov (Set.mem_univ a)
        simp only [Set.mem_iUnion] at this ⊢
        obtain ⟨x, hx, hax⟩ := this
        exact ⟨x, hx, ha, hax⟩
      · exact (measure_biUnion_null_iff htf.countable).mpr hsmall
    exact absurd h0 hpos.ne'
  have hmp : ∀ n : ℕ, 1 < n → MeasurePreserving (Tn n) (volume : Measure 𝕋) volume := by
    intro n hn
    first
    | exact (AddCircle.ergodic_nsmul hn).toMeasurePreserving
    | exact (AddCircle.ergodic_nsmul (T := 1) hn).toMeasurePreserving
    | exact AddCircle.measurePreserving_nsmul (by omega)
  exact ⟨2, 3, volume, le_rfl, by norm_num, hmi, hprob, hal, hmp 2 (by norm_num), hmp 3 (by norm_num)⟩
