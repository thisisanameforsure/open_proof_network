/-! Non-vacuity witness (D-4 step 7): Sylvester's sequence s 0 = 2, s (n+1) = s n ^ 2 - s n + 1 is strictly increasing, s n / s (n-1) ^ 2 = 1 - 1/s + 1/s^2 tends to 1, and the reciprocals telescope to 1 in ℚ. -/

theorem witness : ∃ (a : ℕ → ℕ), StrictMono a ∧ Tendsto (fun n ↦ (a n : ℝ) / a (n - 1) ^ 2) atTop (𝓝 1) ∧ Summable ((1 : ℚ) / a ·) := by
  obtain ⟨s, s0, ss⟩ : ∃ s : ℕ → ℕ, s 0 = 2 ∧ ∀ n, s (n + 1) = s n * (s n - 1) + 1 :=
    ⟨fun n => Nat.rec (motive := fun _ => ℕ) 2 (fun _ t => t * (t - 1) + 1) n, rfl, fun _ => rfl⟩
  have s2 : ∀ n, 2 ≤ s n := by
    intro n
    induction n with
    | zero => rw [s0]
    | succ n ih =>
      rw [ss]
      have h1 : 1 ≤ s n - 1 := by omega
      nlinarith
  have hlt : ∀ n, s n < s (n + 1) := by
    intro n
    rw [ss]
    have h2 := s2 n
    have h1 : 1 ≤ s n - 1 := by omega
    nlinarith
  have sr : ∀ n, (s (n + 1) : ℝ) = (s n : ℝ) ^ 2 - s n + 1 := by
    intro n
    rw [ss, Nat.cast_add, Nat.cast_mul, Nat.cast_sub (by have := s2 n; omega : 1 ≤ s n)]
    push_cast
    ring
  have hne : ∀ n, (s n : ℝ) ≠ 0 := fun n => Nat.cast_ne_zero.2 (by have := s2 n; omega)
  have hne1 : ∀ n, (s n : ℝ) - 1 ≠ 0 := by
    intro n
    have h := s2 n
    have : (2 : ℝ) ≤ s n := by exact_mod_cast h
    linarith
  have hmono : StrictMono s := strictMono_nat_of_lt_succ hlt
  have hinf : Tendsto (fun n => (s n : ℝ)) atTop atTop :=
    tendsto_natCast_atTop_atTop.comp hmono.tendsto_atTop
  have hx : Tendsto (fun n => ((s n : ℝ))⁻¹) atTop (𝓝 0) := tendsto_inv_atTop_zero.comp hinf
  have hinf1 : Tendsto (fun n => (s n : ℝ) - 1) atTop atTop := by
    convert tendsto_atTop_add_const_right atTop (-1 : ℝ) hinf using 2 with n
    ring
  have hx1 : Tendsto (fun n => ((s n : ℝ) - 1)⁻¹) atTop (𝓝 0) := tendsto_inv_atTop_zero.comp hinf1
  refine ⟨s, hmono, ?_, ?_⟩
  · have hg : Tendsto (fun m => 1 - ((s m : ℝ))⁻¹ + ((s m : ℝ))⁻¹ ^ 2) atTop (𝓝 1) := by
      simpa using (tendsto_const_nhds (x := (1 : ℝ))).sub hx |>.add (hx.pow 2)
    refine (hg.comp (tendsto_sub_atTop_nat 1)).congr' ?_
    filter_upwards [eventually_ge_atTop 1] with n hn
    obtain ⟨m, rfl⟩ : ∃ m, n = m + 1 := ⟨n - 1, by omega⟩
    simp only [Function.comp, Nat.add_sub_cancel]
    rw [sr m]
    have := hne m
    field_simp
    try ring
  · have hsum : ∀ n, ∑ i ∈ Finset.range n, 1 / (s i : ℝ) = 1 - 1 / ((s n : ℝ) - 1) := by
      intro n
      induction n with
      | zero => simp [s0]; norm_num
      | succ n ih =>
        rw [Finset.sum_range_succ, ih, sr n]
        have e : (s n : ℝ) ^ 2 - s n + 1 - 1 = s n * (s n - 1) := by ring
        rw [e]
        have := hne n
        have := hne1 n
        field_simp
        ring
    have hR : HasSum (fun n => 1 / (s n : ℝ)) 1 := by
      refine (hasSum_iff_tendsto_nat_of_nonneg (fun n => by positivity) 1).2 ?_
      have hT : Tendsto (fun n => 1 - ((s n : ℝ) - 1)⁻¹) atTop (𝓝 1) := by
        simpa using (tendsto_const_nhds (x := (1 : ℝ))).sub hx1
      exact Tendsto.congr (fun n => by rw [hsum n, one_div]) hT
    have hind : Topology.IsInducing (Rat.castHom ℝ) := Rat.isUniformEmbedding_coe_real.isInducing
    refine ⟨1, (hind.hasSum_iff _ _).1 ?_⟩
    convert hR using 1
    · ext n
      simp
    · simp
