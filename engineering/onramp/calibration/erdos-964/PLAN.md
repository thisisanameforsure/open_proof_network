# erdos-964 — plan: Eberhard's theorem, step by step

Paper: S. Eberhard, *Ratios of consecutive values of the divisor function*, arXiv:2505.00727v2
(CC BY 4.0). Line numbers are those of `main.tex` (the whole paper is lines 100–189).
Every Lean statement below was elaborated (with a `sorry` proof) by the network's fast check
against the pinned Mathlib (target `erdos-402`'s environment, Lean 4.33.1); log ids are in the
table at the end. Nothing here is proved except the two assemblies and two chain tests.

Notation used in this document only (the Lean writes everything out; there is no `defs/`):

- `d(n)` is `(Nat.divisors n).card`.
- `InR(v)` is `{n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) = v}.Infinite`:
  the paper's "v ∈ R", R being the set of values taken infinitely often by d(n+1)/d(n).
- `F z` is `(((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)`: the paper's
  f(x, y) = (x+1)(y+1)/(x+y+1) at the pair z = (x, y).
- `InE2(L, r)` is `∃ p₁ p₂ : ℕ, p₁.Prime ∧ p₂.Prime ∧ p₁ ≠ p₂ ∧ C < p₁ ∧ C < p₂ ∧ L = r * (p₁ * p₂)`:
  the paper's "L / r ∈ E₂(C)" (it says both that r divides L and that the quotient is a product
  of two distinct primes above C).
- The paper's even `a` is written `2 * b` throughout, so a₁, a₂, a₃ = 2b, 2b+1, 2b+2 and the
  paper's ½a₁, ½a₃ are `b`, `b + 1`. In step (C) the paper's a = 4·(odd) is b = 2·(odd).

## Why `(Nat.divisors n).card` and not `ArithmeticFunction.sigma 0 n`

Both are available and equal (`ArithmeticFunction.sigma_zero_apply`, checked in `sanity.lean`).
The card form is chosen because (1) it needs no `open scoped` notation and no namespace, so a
statement reads the same wherever it is inlined; (2) the lemmas the paper's computations need
are stated for it directly: `Nat.Coprime.card_divisors_mul` (d(mn) = d(m)d(n) for coprime m, n),
`Nat.card_divisors` (d(n) = ∏ over prime factors of (exponent + 1)), `Nat.divisors_prime_pow`
and `Nat.Prime.divisors`; (3) small cases close by `decide`. A prover who prefers the
multiplicative-function API can rewrite with `← ArithmeticFunction.sigma_zero_apply` and use
`ArithmeticFunction.isMultiplicative_sigma`.

## Dependency structure

```
Opn.erdos_964  (root: density)
  └─ Opn.eberhard_theorem            the paper's theorem (abstract, lines 99–102; lines 112–114)
       ├─ (T)  Opn.ggpy_theorem                  Theorem 1 (GGPY)            lines 116–123   OPEN, known
       ├─ (S)  Opn.ratio_computations            the three ratio computations lines 125–141
       ├─ (O)  Opn.one_of_three_values           R has one of three values    lines 142–148   uses T, S
       ├─ (M)  Opn.modified_values               the values with e₁,e₂,e₃     lines 149–154   uses O
       ├─ (E)  Opn.equalised_value               the equalised value is in R  lines 155–166   uses M
       ├─ (C)  Opn.choice_product_identity       choice of a, r; the identity lines 168–180
       ├─ (P)  Opn.ratio_set_contains_products   "Thus R contains 4/3 ∏ ∏"    lines 168–180   uses E, C
       ├─ (G)  Opn.ratio_set_contains_subgroup   R contains the subgroup G    line 181        uses P
       ├─ (Q1) Opn.generators_naturals           G has every prime (induction) line 183
       └─ (Q)  Opn.generators_all_rationals      G = Q_{>0}                   line 183        uses Q1
```

Twelve statements. As a skeleton of `Opn.eberhard_theorem` the ten steps are ten labelled
`have … := sorry` holes in this order; a hole inherits the holes before it as hypotheses
(F11-Q22), which is exactly the "uses" column: each hole's own node reads "earlier holes →
this step". The final line of the skeleton is assembly 2 below (it uses only G and Q). (T) is
the one hole that is never proved; it gets a literature record. Whether (S), (C), (Q1) are
better made sub-holes one level down (of O, P, Q) is the lead's call: they use no earlier
step, so as top-level holes they come out as hypothesis-free statements, which is the easiest
shape to prove and to witness, and that is the cut recommended here.

## The statements

### Root — Erdős's question (lines 112; abstract 99–102)
Gloss: the ratios d(n+1)/d(n), n ≥ 1, come within ε of every positive real.
```lean
theorem Opn.erdos_964 :
    ∀ x : ℝ, 0 < x → ∀ ε : ℝ, 0 < ε → ∃ n : ℕ, 0 < n ∧
      |((n + 1).divisors.card : ℝ) / (n.divisors.card : ℝ) - x| < ε := by
  sorry
```

### The paper's theorem (abstract, lines 99–102; "for every rational x > 0 there are infinitely many solutions", line 113)
Gloss: every positive rational q equals d(n+1)/d(n) for infinitely many n ≥ 1.
```lean
theorem Opn.eberhard_theorem :
    ∀ q : ℚ, 0 < q →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) = q}.Infinite := by
  sorry
```

### (T) Theorem 1 (Goldston–Graham–Pintz–Yıldırım) (lines 116–123) — open, known in the literature
Gloss: for three forms aᵢx + 1 and moduli rᵢ meeting the three coprimality conditions, and any
C, some pair i < j has infinitely many positive x at which both (aᵢx+1)/rᵢ and (aⱼx+1)/rⱼ are
products of two distinct primes larger than C. Indices 1, 2, 3 of the paper are `0, 1, 2 : Fin 3`.
```lean
theorem Opn.ggpy_theorem :
    ∀ a r : Fin 3 → ℕ, (∀ i, 0 < a i) → (∀ i, 0 < r i) →
      (∀ i, Nat.gcd (r i) (a i) = 1) →
      (∀ i j, i ≠ j → Int.gcd (r i : ℤ) ((a i : ℤ) - (a j : ℤ)) = 1) →
      (∀ i j, i ≠ j → Nat.gcd (r i) (r j) = 1) →
      ∀ C : ℕ, ∃ i j : Fin 3, i < j ∧
        {x : ℕ | 0 < x ∧
          (∃ p₁ p₂ : ℕ, p₁.Prime ∧ p₂.Prime ∧ p₁ ≠ p₂ ∧ C < p₁ ∧ C < p₂ ∧
            a i * x + 1 = r i * (p₁ * p₂)) ∧
          (∃ p₁ p₂ : ℕ, p₁.Prime ∧ p₂.Prime ∧ p₁ ≠ p₂ ∧ C < p₁ ∧ C < p₂ ∧
            a j * x + 1 = r j * (p₁ * p₂))}.Infinite := by
  sorry
```

### (S) The three ratio computations (lines 125–141)
Gloss: with a = 2b and C bounding every prime factor of a₁a₂a₃r₁r₂r₃: if L₁/r₁, L₂/r₂ ∈ E₂(C)
then n = a₁L₂(x) has d(n+1)/d(n) = d(a₂r₁)/d(a₁r₂); likewise for the pairs (2,3) with
n = a₂L₃(x) and (1,3) with n = ½a₁L₃(x). Uses no earlier step.
```lean
theorem Opn.ratio_computations :
    ∀ b r₁ r₂ r₃ C x : ℕ, 0 < b → 0 < r₁ → 0 < r₂ → 0 < r₃ →
      (∀ p : ℕ, p.Prime → p ∣ (2 * b) * (2 * b + 1) * (2 * b + 2) * r₁ * r₂ * r₃ → p ≤ C) →
      (((∃ p₁ p₂ : ℕ, p₁.Prime ∧ p₂.Prime ∧ p₁ ≠ p₂ ∧ C < p₁ ∧ C < p₂ ∧
            2 * b * x + 1 = r₁ * (p₁ * p₂)) ∧
          (∃ p₁ p₂ : ℕ, p₁.Prime ∧ p₂.Prime ∧ p₁ ≠ p₂ ∧ C < p₁ ∧ C < p₂ ∧
            (2 * b + 1) * x + 1 = r₂ * (p₁ * p₂))) →
        ((2 * b * ((2 * b + 1) * x + 1) + 1).divisors.card : ℚ) /
            ((2 * b * ((2 * b + 1) * x + 1)).divisors.card : ℚ) =
          (((2 * b + 1) * r₁).divisors.card : ℚ) / ((2 * b * r₂).divisors.card : ℚ)) ∧
      (((∃ p₁ p₂ : ℕ, p₁.Prime ∧ p₂.Prime ∧ p₁ ≠ p₂ ∧ C < p₁ ∧ C < p₂ ∧
            (2 * b + 1) * x + 1 = r₂ * (p₁ * p₂)) ∧
          (∃ p₁ p₂ : ℕ, p₁.Prime ∧ p₂.Prime ∧ p₁ ≠ p₂ ∧ C < p₁ ∧ C < p₂ ∧
            (2 * b + 2) * x + 1 = r₃ * (p₁ * p₂))) →
        (((2 * b + 1) * ((2 * b + 2) * x + 1) + 1).divisors.card : ℚ) /
            (((2 * b + 1) * ((2 * b + 2) * x + 1)).divisors.card : ℚ) =
          (((2 * b + 2) * r₂).divisors.card : ℚ) / (((2 * b + 1) * r₃).divisors.card : ℚ)) ∧
      (((∃ p₁ p₂ : ℕ, p₁.Prime ∧ p₂.Prime ∧ p₁ ≠ p₂ ∧ C < p₁ ∧ C < p₂ ∧
            2 * b * x + 1 = r₁ * (p₁ * p₂)) ∧
          (∃ p₁ p₂ : ℕ, p₁.Prime ∧ p₂.Prime ∧ p₁ ≠ p₂ ∧ C < p₁ ∧ C < p₂ ∧
            (2 * b + 2) * x + 1 = r₃ * (p₁ * p₂))) →
        ((b * ((2 * b + 2) * x + 1) + 1).divisors.card : ℚ) /
            ((b * ((2 * b + 2) * x + 1)).divisors.card : ℚ) =
          (((b + 1) * r₁).divisors.card : ℚ) / ((b * r₃).divisors.card : ℚ)) := by
  sorry
```

### (O) R contains one of three values (lines 142–148)
Gloss: for b ≥ 1 and pairwise coprime odd r₁, r₂, r₃ with (rᵢ, aᵢ) = 1, one of
d(a₂r₁)/d(a₁r₂), d(a₃r₂)/d(a₂r₃), d(½a₃r₁)/d(½a₁r₃) is attained infinitely often. From (T), (S).
```lean
theorem Opn.one_of_three_values :
    ∀ b r₁ r₂ r₃ : ℕ, 0 < b → Odd r₁ → Odd r₂ → Odd r₃ →
      Nat.Coprime r₁ r₂ → Nat.Coprime r₁ r₃ → Nat.Coprime r₂ r₃ →
      Nat.Coprime r₁ (2 * b) → Nat.Coprime r₂ (2 * b + 1) → Nat.Coprime r₃ (2 * b + 2) →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
          (((2 * b + 1) * r₁).divisors.card : ℚ) / ((2 * b * r₂).divisors.card : ℚ)}.Infinite ∨
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
          (((2 * b + 2) * r₂).divisors.card : ℚ) /
            (((2 * b + 1) * r₃).divisors.card : ℚ)}.Infinite ∨
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
          (((b + 1) * r₁).divisors.card : ℚ) / ((b * r₃).divisors.card : ℚ)}.Infinite := by
  sorry
```

### (M) The modified values (lines 149–154)
Gloss: the same with arbitrary positive integers e₁, e₂, e₃ multiplied in (the paper's
rᵢ' = rᵢ pᵢ^(eᵢ−1) for fresh primes pᵢ). From (O).
```lean
theorem Opn.modified_values :
    ∀ b r₁ r₂ r₃ : ℕ, 0 < b → Odd r₁ → Odd r₂ → Odd r₃ →
      Nat.Coprime r₁ r₂ → Nat.Coprime r₁ r₃ → Nat.Coprime r₂ r₃ →
      Nat.Coprime r₁ (2 * b) → Nat.Coprime r₂ (2 * b + 1) → Nat.Coprime r₃ (2 * b + 2) →
      ∀ e₁ e₂ e₃ : ℕ, 0 < e₁ → 0 < e₂ → 0 < e₃ →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
          ((((2 * b + 1) * r₁).divisors.card : ℚ) * (e₁ : ℚ)) /
            (((2 * b * r₂).divisors.card : ℚ) * (e₂ : ℚ))}.Infinite ∨
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
          ((((2 * b + 2) * r₂).divisors.card : ℚ) * (e₂ : ℚ)) /
            ((((2 * b + 1) * r₃).divisors.card : ℚ) * (e₃ : ℚ))}.Infinite ∨
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
          ((((b + 1) * r₁).divisors.card : ℚ) * (e₁ : ℚ)) /
            (((b * r₃).divisors.card : ℚ) * (e₃ : ℚ))}.Infinite := by
  sorry
```

### (E) The equalised value (lines 155–166)
Gloss: d(a₂r₁)d(a₃r₂)d(½a₁r₃) / (d(a₁r₂)d(a₂r₃)d(½a₃r₁)) ∈ R (the paper's choice of e₁, e₂, e₃
makes the three candidates equal). From (M).
```lean
theorem Opn.equalised_value :
    ∀ b r₁ r₂ r₃ : ℕ, 0 < b → Odd r₁ → Odd r₂ → Odd r₃ →
      Nat.Coprime r₁ r₂ → Nat.Coprime r₁ r₃ → Nat.Coprime r₂ r₃ →
      Nat.Coprime r₁ (2 * b) → Nat.Coprime r₂ (2 * b + 1) → Nat.Coprime r₃ (2 * b + 2) →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
          ((((2 * b + 1) * r₁).divisors.card : ℚ) * (((2 * b + 2) * r₂).divisors.card : ℚ) *
              ((b * r₃).divisors.card : ℚ)) /
            (((2 * b * r₂).divisors.card : ℚ) * (((2 * b + 1) * r₃).divisors.card : ℚ) *
              (((b + 1) * r₁).divisors.card : ℚ))}.Infinite := by
  sorry
```

### (C) The choice of a and r, and the product identity (lines 168–180)
Gloss: for distinct odd primes p₁..p_k, q₁..q_l and positive exponents, with
a = 4∏pᵢ^xᵢ∏qⱼ^uⱼ (so b = 2∏∏) and (r₁, r₂, r₃) = (1, ∏pᵢ^yᵢ, ∏qⱼ^vⱼ): the hypotheses of (E)
hold, and the equalised value equals 4/3 · ∏ f(xᵢ,yᵢ) · ∏ f(uⱼ,vⱼ)⁻¹. Uses no earlier step.
```lean
theorem Opn.choice_product_identity :
    ∀ (k l : ℕ) (P : Fin k → ℕ) (Q : Fin l → ℕ) (x y : Fin k → ℕ) (u v : Fin l → ℕ),
      (∀ i, (P i).Prime ∧ P i ≠ 2) → (∀ j, (Q j).Prime ∧ Q j ≠ 2) →
      Function.Injective P → Function.Injective Q → (∀ i j, P i ≠ Q j) →
      (∀ i, 0 < x i ∧ 0 < y i) → (∀ j, 0 < u j ∧ 0 < v j) →
      ∀ b r₂ r₃ : ℕ, b = 2 * ((∏ i, P i ^ x i) * ∏ j, Q j ^ u j) →
        r₂ = ∏ i, P i ^ y i → r₃ = ∏ j, Q j ^ v j →
        (Odd r₂ ∧ Odd r₃ ∧ Nat.Coprime r₂ r₃ ∧ Nat.Coprime r₂ (2 * b + 1) ∧
          Nat.Coprime r₃ (2 * b + 2)) ∧
        (((2 * b + 1) * 1).divisors.card : ℚ) * (((2 * b + 2) * r₂).divisors.card : ℚ) *
              ((b * r₃).divisors.card : ℚ) /
            (((2 * b * r₂).divisors.card : ℚ) * (((2 * b + 1) * r₃).divisors.card : ℚ) *
              (((b + 1) * 1).divisors.card : ℚ)) =
          (4 : ℚ) / 3 *
            (∏ i, (((x i : ℚ) + 1) * ((y i : ℚ) + 1)) / ((x i : ℚ) + (y i : ℚ) + 1)) *
            (∏ j, ((u j : ℚ) + (v j : ℚ) + 1) / (((u j : ℚ) + 1) * ((v j : ℚ) + 1))) := by
  sorry
```

### (P) "Thus R contains" the displayed product (lines 168–180)
Gloss: 4/3 · ∏ᵢ f(xᵢ,yᵢ) · ∏ⱼ f(uⱼ,vⱼ)⁻¹ ∈ R for all finite families of positive integers.
From (E) with r₁ = 1 and (C), choosing k + l distinct odd primes.
```lean
theorem Opn.ratio_set_contains_products :
    ∀ (k l : ℕ) (x y : Fin k → ℕ) (u v : Fin l → ℕ),
      (∀ i, 0 < x i ∧ 0 < y i) → (∀ j, 0 < u j ∧ 0 < v j) →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
          (4 : ℚ) / 3 *
            (∏ i, (((x i : ℚ) + 1) * ((y i : ℚ) + 1)) / ((x i : ℚ) + (y i : ℚ) + 1)) *
            (∏ j, ((u j : ℚ) + (v j : ℚ) + 1) / (((u j : ℚ) + 1) * ((v j : ℚ) + 1)))}.Infinite := by
  sorry
```

### (G) R contains the subgroup G generated by the values of f (line 181)
Gloss: every product of values f(x,y), x, y ≥ 1, divided by another such product is in R.
"Noting that 4/3 = f(1,1)". From (P). PROVED from (P) in the plan lane
(`lean/plan/chain_G_from_P.lean`).
```lean
theorem Opn.ratio_set_contains_subgroup :
    ∀ N D : List (ℕ × ℕ), (∀ z ∈ N, 0 < z.1 ∧ 0 < z.2) → (∀ z ∈ D, 0 < z.1 ∧ 0 < z.2) →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
        (N.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod /
        (D.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod}.Infinite := by
  sorry
```

### (Q1) G contains every prime — the paper's induction (line 183)
Gloss: every positive integer n is a product of values of f divided by another such product
(2 = f(2,3); p = 2x+1 = (x+1)²/f(x,x); stated for all n ≥ 1 so that strong induction applies as
written). Uses no earlier step.
```lean
theorem Opn.generators_naturals :
    ∀ n : ℕ, 0 < n → ∃ N D : List (ℕ × ℕ),
      (∀ z ∈ N, 0 < z.1 ∧ 0 < z.2) ∧ (∀ z ∈ D, 0 < z.1 ∧ 0 < z.2) ∧
      (n : ℚ) =
        (N.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod /
        (D.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod := by
  sorry
```

### (Q) G = Q_{>0} (line 183)
Gloss: every positive rational is a product of values of f divided by another such product.
From (Q1): q = num/den, swap and concatenate the lists.
```lean
theorem Opn.generators_all_rationals :
    ∀ q : ℚ, 0 < q → ∃ N D : List (ℕ × ℕ),
      (∀ z ∈ N, 0 < z.1 ∧ 0 < z.2) ∧ (∀ z ∈ D, 0 < z.1 ∧ 0 < z.2) ∧
      q =
        (N.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod /
        (D.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod := by
  sorry
```

## The assemblies (both proved, `sorry`-free, fast check `okay: true`)

### Assembly 1: root from the paper's theorem — `lean/plan/assembly_root.lean`
```lean
/-- Assembly 1: the root (density) from the paper's theorem. -/
theorem Opn.assembly_root
    (hE : ∀ q : ℚ, 0 < q →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) = q}.Infinite) :
    ∀ x : ℝ, 0 < x → ∀ ε : ℝ, 0 < ε → ∃ n : ℕ, 0 < n ∧
      |((n + 1).divisors.card : ℝ) / (n.divisors.card : ℝ) - x| < ε := by
  intro x hx ε hε
  -- the positive rationals are dense in (0, ∞): pick a rational q with x < q < x + ε
  obtain ⟨q, hq1, hq2⟩ := exists_rat_btwn (show x < x + ε by linarith)
  have hq : (0 : ℚ) < q := by exact_mod_cast hx.trans hq1
  -- the paper's theorem: q is attained (infinitely often, so at least once)
  obtain ⟨n, hn, hn2⟩ := (hE q hq).nonempty
  refine ⟨n, hn, ?_⟩
  have h : ((n + 1).divisors.card : ℝ) / (n.divisors.card : ℝ) = (q : ℝ) := by
    rw [← hn2]; push_cast; rfl
  rw [h, abs_lt]
  constructor <;> linarith
```

### Assembly 2: the paper's theorem from (G) and (Q) — `lean/plan/assembly_theorem.lean`
The skeleton's closing lines. (T), (S), (O), (M), (E), (C), (P), (Q1) are in scope there and not
used by it: each is used by the step named in the structure above.
```lean
/-- Assembly 2: the paper's theorem from (G) "R contains G" and (Q) "G is all of Q>0". -/
theorem Opn.assembly_theorem
    (hG : ∀ N D : List (ℕ × ℕ), (∀ z ∈ N, 0 < z.1 ∧ 0 < z.2) → (∀ z ∈ D, 0 < z.1 ∧ 0 < z.2) →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) =
        (N.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod /
        (D.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod}.Infinite)
    (hQ : ∀ q : ℚ, 0 < q → ∃ N D : List (ℕ × ℕ),
      (∀ z ∈ N, 0 < z.1 ∧ 0 < z.2) ∧ (∀ z ∈ D, 0 < z.1 ∧ 0 < z.2) ∧
      q =
        (N.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod /
        (D.map fun z => (((z.1 : ℚ) + 1) * ((z.2 : ℚ) + 1)) / ((z.1 : ℚ) + (z.2 : ℚ) + 1)).prod) :
    ∀ q : ℚ, 0 < q →
      {n : ℕ | 0 < n ∧ ((n + 1).divisors.card : ℚ) / (n.divisors.card : ℚ) = q}.Infinite := by
  intro q hq
  -- G = Q>0: q is a product of values of f and their inverses
  obtain ⟨N, D, hN, hD, hrep⟩ := hQ q hq
  -- R contains G
  have h := hG N D hN hD
  rw [← hrep] at h
  exact h
```

### Chain tests (proved)
- `lean/plan/chain_G_from_P.lean`: (P) ⇒ (G), the list/`Fin` bookkeeping and 4/3 = f(1,1).
  This is a complete proof of step (G) given (P).
- `lean/plan/chain_E_from_M.lean`: (M) ⇒ (E) with the paper's e₁, e₂, e₃. This is a complete
  proof of step (E) given (M).

Chain links NOT machine-checked (argued by hand, see Precision): (T),(S) ⇒ (O); (O) ⇒ (M);
(E),(C) ⇒ (P); (Q1) ⇒ (Q).

## Relation to the Formal Conjectures registry

Registry (`FormalConjectures/ErdosProblems/964.lean`, Apache-2.0, read 2026-12-01 for
comparison only): `theorem erdos_964 : Set.Ioi (0 : ℝ) ⊆ closure (tauRatio '' Set.Ici 1)` with
`tauRatio n = (σ 0 (n + 1) : ℝ) / (σ 0 n : ℝ)`; and a variant `erdos_964.variants.eberhard
(q : ℚ) (hq : 0 < q) : {n : ℕ | 0 < n ∧ tauRatio n = q}.Infinite`.

- The network's root is **equivalent** to the registry's `erdos_964`. Proved, `sorry`-free,
  with `tauRatio` written out: `lean/plan/registry_relation.lean`
  (`Opn.erdos_964_iff_registry`, by `Metric.mem_closure_iff` and
  `ArithmeticFunction.sigma_zero_apply`).
- The network's `Opn.eberhard_theorem` is the registry's variant with the ratio computed in ℚ
  instead of ℝ (the registry compares a real `tauRatio n` with the cast of `q`); the two are
  equivalent because the cast ℚ → ℝ is injective and commutes with division (not machine-checked).

## Precision — where the Lean is more careful than the paper, and each choice

1. **n ≥ 1 everywhere.** Lean's `Nat.divisors 0 = ∅`, so d(0) = 0 and the ratio at n = 0 is the
   junk value 0 (`sanity.lean`). Every statement asks `0 < n`. With n ≥ 1 both counts are
   positive, so the division is a genuine one.
2. **Root in ε-form over ℝ.** "Dense in (0, ∞)" is read as: every x > 0 is a limit point of the
   ratios. All ratios are positive, so there is no question of density "in a larger set".
3. **Paper's theorem in ℚ.** Equality `(d(n+1) : ℚ) / (d(n) : ℚ) = q`, with a `Set.Infinite`
   set of naturals.
4. **Theorem 1, hypothesis by hypothesis.** "positive integers": `0 < a i`, `0 < r i` over ℕ.
   "(rᵢ, aᵢ) = 1": `Nat.gcd (r i) (a i) = 1` for each i. "(rᵢ, aᵢ − aⱼ) = 1 for all i ≠ j":
   `Int.gcd (r i) (a i − a j) = 1` over ℤ for all six ordered pairs, because the difference can
   be negative (a natural subtraction would truncate it to 0 and make the hypothesis false or
   wrong). "(rᵢ, rⱼ) = 1 for all i ≠ j": `Nat.gcd (r i) (r j) = 1`. "Lᵢ(x) = aᵢx + 1":
   `a i * x + 1`. "Lᵢ(x)/rᵢ ∈ E₂(C)": `a i * x + 1 = r i * (p₁ * p₂)` with p₁ ≠ p₂ prime and
   `C < p₁`, `C < p₂`; this avoids natural division and says rᵢ ∣ Lᵢ(x). "C any positive
   integer": the Lean says `∀ C : ℕ`, so C = 0 is allowed. That is not a strengthening: the
   C = 0 instance follows from the C = 1 instance (primes exceed 1 anyway). "indices i < j":
   `∃ i j : Fin 3, i < j`. "infinitely many positive integers x": `{x : ℕ | 0 < x ∧ …}.Infinite`.
   The same pair of primes is not required for the two forms (each form has its own ∃).
   Degenerate inputs the paper's sentence allows (aᵢ = aⱼ, which forces rᵢ = rⱼ = 1 through
   gcd(rᵢ, 0) = rᵢ) are allowed in the Lean too; the conclusion is still true there (it then
   asks only for one form to hit E₂(C) infinitely often, which Dirichlet's theorem gives), so
   the statement is not made false by them. Whether GGPY's Corollary 2.1 as printed covers
   repeated forms was NOT checked against the IMRN paper; the paper's own use has distinct aᵢ.
5. **a even is a = 2b.** No natural division anywhere: ½a₁ = b, ½a₃ = b + 1, and the paper's
   identity a₂L₁ − a₁L₂ = a₃L₂ − a₂L₃ = ½a₃L₁ − ½a₁L₃ = 1 appears as "n + 1 is the other
   product" inside (S): n = 2b((2b+1)x+1), n+1 = (2b+1)(2bx+1); n = (2b+1)((2b+2)x+1),
   n+1 = (2b+2)((2b+1)x+1); n = b((2b+2)x+1), n+1 = (b+1)(2bx+1). All three checked by hand.
6. **(S) needs less than the paper assumes.** No coprimality or oddness of the rᵢ is used:
   only that p₁ ≠ p₂ are primes above C and C bounds the prime factors of a₁a₂a₃r₁r₂r₃
   (d(m·r·p₁p₂) = 4·d(m·r) when p₁, p₂ ∤ m·r). The paper takes C to be *the largest* prime
   factor; the Lean takes any bound (a = 2b ≥ 2, so the product always has a prime factor, but
   the Lean does not need that). x is any natural number in (S) (x = 0 is vacuous).
7. **(O): oddness is what gives (rᵢ, aᵢ − aⱼ) = 1.** The differences are ±1 and ±2; the paper
   says "odd" in line 129 and "(rᵢ, 2) = 1" in line 174. `Odd r` also gives `0 < r`. The Lean
   must also do what the paper leaves silent: x ↦ n is injective and n > 0, so infinitely many
   x give infinitely many n; and d(·) ≠ 0 for the casts.
8. **(M): the primes are inside the proof.** The statement quantifies over e₁, e₂, e₃ > 0 only.
   The prover must produce three distinct primes not dividing a₁a₂a₃r₁r₂r₃ (hence odd, as a is
   even): the paper does not say why they exist (infinitely many primes). rᵢ' = rᵢ·pᵢ^(eᵢ−1)
   uses a natural subtraction inside the proof only (eᵢ ≥ 1, so it is exact; eᵢ = 1 gives
   rᵢ' = rᵢ). Checked: rᵢ' odd, pairwise coprime, (rᵢ', aᵢ) = 1; and pᵢ ∤ b, b+1 follows from
   pᵢ ∤ 2b(2b+2), which the third value needs.
9. **(E): the exponents.** With A = d(a₂r₁), B = d(a₁r₂), Cc = d(a₃r₂), D = d(a₂r₃),
   E = d(½a₃r₁), F = d(½a₁r₃): e₁ = A·Cc·F², e₂ = A·D·E·F, e₃ = B·D·E² make all three values
   A·Cc·F/(B·D·E). Verified by hand and by `chain_E_from_M.lean`. They are positive because
   every argument of d is positive.
10. **(C): what the identity really uses.** a ≡ 0 mod 4 (so d(a) = 3·…, and ½a + 1 is odd,
    giving d(a+2) = 2·d(½a+1)); pᵢ, qⱼ ∣ a so they divide neither a+1 nor a+2 (odd primes);
    exponents xᵢ, uⱼ ≥ 1 are needed for that, yᵢ, vⱼ ≥ 1 are the paper's and are kept.
    "Distinct odd primes" is `Function.Injective P`, `Function.Injective Q`, `P i ≠ Q j`,
    `(P i).Prime ∧ P i ≠ 2`. r₁ = 1 is written as `… * 1` so that the left side is literally
    (E)'s value at r₁ = 1. b, r₂, r₃ are bound by equations rather than `let`. k = 0 or l = 0
    (empty products) is allowed and gives 4/3 at k = l = 0 (`sanity.lean`: b = 2,
    d(5)d(6)d(2)/(d(4)d(5)d(3)) = 4/3). The paper's check "(rᵢ, aᵢ) = (rᵢ, 2) = (rᵢ, rⱼ) = 1"
    is the first conjunct, minus the parts that are trivial for r₁ = 1.
    Hand computation of the identity: numerator d(a+1) · 2d(½a+1)∏(yᵢ+1) · 2∏(xᵢ+1)∏(uⱼ+vⱼ+1);
    denominator 3∏(xᵢ+yᵢ+1)∏(uⱼ+1) · d(a+1)∏(vⱼ+1) · d(½a+1).
11. **(P) and (G): no Mathlib `Subgroup`.** ℚ_{>0} is not a group in Mathlib without a subtype
    or units; "the subgroup generated by {f(x,y)}" is written as "a product of a list of values
    of f divided by a product of another list". (P) is the paper's display with `Fin k`,
    `Fin l` families, matching "p₁,…,p_k, q₁,…,q_l"; (G) is the list form. Repeated pairs
    (x,y) are allowed in both, as a subgroup needs; the prover of (P) must supply k + l
    *distinct* odd primes (e.g. `Nat.nth Nat.Prime (i + 1)`), which the paper does not spell out.
12. **(Q1) is stated for every positive integer, not only primes**, so the paper's "x + 1 is a
    product of primes smaller than p" is the strong induction hypothesis itself. Cases: n = 1
    (empty lists); n = 2 = f(2,3); n composite (two smaller factors); n = 2x+1 an odd prime,
    x ≥ 1, x + 1 < n, n = (x+1)²/f(x,x) since f(x,x) = (x+1)²/(2x+1). The paper's "p = 2x+1 > 2"
    covers every odd prime; p = 2 is the base case. Checked: f(2,3) = 3·4/6 = 2.
13. **Nothing in the paper was found wrong.** Two silent points (existence of the fresh primes
    in (M) and of k + l distinct odd primes in (P)), one unstated use (oddness gives the
    (rᵢ, aᵢ − aⱼ) condition), and the paper's C ("the largest prime factor") being more
    specific than needed. The typo "three expression" (line 155) is not mathematical.

## Hazards

The service's hazards mode (`POST /check`, `"mode": "hazards"`, the statement as `statement`)
was run on each statement against `erdos-402`'s checkers (`auto-implicit`, `div-zero`,
`int-trunc`, `junk-value`, `nat-sub`, `off-by-one-range`, `unused-binder`):

| statement | hazards run | findings |
|---|---|---|
| `Opn.erdos_964` | ran (log 01M8SMSY10HF0SDFHTFR6MHVYS) | `div-zero` at `↑(n + 1).divisors.card / ↑n.divisors.card` |
| `Opn.eberhard_theorem` | ran (log 01M8SN7PERPY0YGRG6VGGQ4CCT) | `div-zero` at `↑(n + 1).divisors.card / ↑n.divisors.card` |
| `Opn.ggpy_theorem` | ran (log 01M8SMTMFRMQE2THNTD3P6ZG4Q) | none |
| `Opn.ratio_computations` | ran (log 01M8SN7RD8E3BCJJV8664JDTSF) | `div-zero` at `↑((2 * b + 1) * ((2 * b + 2) * x + 1) + 1).divisors.card / ↑((2 * b + 1) * ((2 * b + 2) * x + 1)).divisors.card`; `div-zero` at `↑((2 * b + 1) * r₁).divisors.card / ↑(2 * b * r₂).divisors.card`; `div-zero` at `↑((2 * b + 2) * r₂).divisors.card / ↑((2 * b + 1) * r₃).divisors.card`; `div-zero` at `↑((b + 1) * r₁).divisors.card / ↑(b * r₃).divisors.card`; `div-zero` at `↑(2 * b * ((2 * b + 1) * x + 1) + 1).divisors.card / ↑(2 * b * ((2 * b + 1) * x + 1)).divisors.card`; `div-zero` at `↑(b * ((2 * b + 2) * x + 1) + 1).divisors.card / ↑(b * ((2 * b + 2) * x + 1)).divisors.card` |
| `Opn.one_of_three_values` | ran (log 01M8SN7TBRV8QM9EGV1RVJMWF8) | `div-zero` at `↑((2 * b + 1) * r₁).divisors.card / ↑(2 * b * r₂).divisors.card`; `div-zero` at `↑((2 * b + 2) * r₂).divisors.card / ↑((2 * b + 1) * r₃).divisors.card`; `div-zero` at `↑((b + 1) * r₁).divisors.card / ↑(b * r₃).divisors.card`; `div-zero` at `↑(n + 1).divisors.card / ↑n.divisors.card` |
| `Opn.modified_values` | ran (log 01M8SN7X9GNRFKNYXBYBRYEXZT) | `div-zero` at `↑((2 * b + 1) * r₁).divisors.card * ↑e₁ / (↑(2 * b * r₂).divisors.card * ↑e₂)`; `div-zero` at `↑((2 * b + 2) * r₂).divisors.card * ↑e₂ / (↑((2 * b + 1) * r₃).divisors.card * ↑e₃)`; `div-zero` at `↑((b + 1) * r₁).divisors.card * ↑e₁ / (↑(b * r₃).divisors.card * ↑e₃)`; `div-zero` at `↑(n + 1).divisors.card / ↑n.divisors.card` |
| `Opn.equalised_value` | ran (log 01M8SN9A70GXA6H3JD16GY343V) | `div-zero` at `↑((2 * b + 1) * r₁).divisors.card * ↑((2 * b + 2) * r₂).divisors.card * ↑(b * r₃).divisors.card / (↑(2 * b * r₂).divisors.card * ↑((2 * b + 1) * r₃).divisors.card * ↑((b + 1) * r₁).divisors.card)`; `div-zero` at `↑(n + 1).divisors.card / ↑n.divisors.card` |
| `Opn.choice_product_identity` | ran (log 01M8SN9C5GHRJC9PGJR6R4717H) | `div-zero` at `(↑(u j) + ↑(v j) + 1) / ((↑(u j) + 1) * (↑(v j) + 1))`; `div-zero` at `(↑(x i) + 1) * (↑(y i) + 1) / (↑(x i) + ↑(y i) + 1)`; `div-zero` at `↑((2 * b + 1) * 1).divisors.card * ↑((2 * b + 2) * r₂).divisors.card * ↑(b * r₃).divisors.card / (↑(2 * b * r₂).divisors.card * ↑((2 * b + 1) * r₃).divisors.card * ↑((b + 1) * 1).divisors.card)` |
| `Opn.ratio_set_contains_products` | ran (log 01M8SN9E40Z7AETQ2GBH0B7Z6X) | `div-zero` at `(↑(u j) + ↑(v j) + 1) / ((↑(u j) + 1) * (↑(v j) + 1))`; `div-zero` at `(↑(x i) + 1) * (↑(y i) + 1) / (↑(x i) + ↑(y i) + 1)`; `div-zero` at `↑(n + 1).divisors.card / ↑n.divisors.card` |
| `Opn.ratio_set_contains_subgroup` | ran (log 01M8SNA2M88F3DX7MXTWT501QP) | `div-zero` at `(List.map (fun z => (↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)) N).prod / (List.map (fun z => (↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)) D).prod`; `div-zero` at `(↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)`; `div-zero` at `↑(n + 1).divisors.card / ↑n.divisors.card` |
| `Opn.generators_naturals` | ran (log 01M8SN9G2GKE5612RTEDAXYJSW) | `div-zero` at `(List.map (fun z => (↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)) N).prod / (List.map (fun z => (↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)) D).prod`; `div-zero` at `(↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)` |
| `Opn.generators_all_rationals` | ran (log 01M8SN9J106JVHBA2H8J4N3ZM4) | `div-zero` at `(List.map (fun z => (↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)) N).prod / (List.map (fun z => (↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)) D).prod`; `div-zero` at `(↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)` |

(Locations are shown with line breaks collapsed; the exact strings to copy into
`acknowledged_hazards` are in `lean/plan/checks/haz_<name>.ans.json`.) Only `div-zero` fires.
The findings on `(↑z.1 + 1) * (↑z.2 + 1) / (↑z.1 + ↑z.2 + 1)` and its `Fin` forms are f's
denominator x + y + 1 (a cast natural plus one, never zero) and (u+1)(v+1) (likewise); the
quotient of the two list products has a product of positive rationals as divisor.

Every other `div-zero` finding is the ratio `↑(n + 1).divisors.card / ↑n.divisors.card` (or a value
`d(·)/d(·)`): acknowledge it with the justification "the statement requires 0 < n, so
n.divisors.card ≥ 1 and the divisor is non-zero" (for the value quotients: "every argument of
the divisor count is a product of positive integers, so the count is non-zero"). The root needs
that acknowledgement in its intake (`acknowledged_hazards`, checker `div-zero`, location exactly
as printed). No statement uses natural subtraction, natural division or a range; the integer
subtraction in (T) is over ℤ by design.

## Lanes (4 agents, disjoint)

Statements that use no earlier step can be proved **now**, before any node exists, as standalone
files against the fast check: (S), (C), (Q1); and, as implications from the earlier statements
taken as hypotheses (exactly the shape their hole nodes will have): (O), (M), (P), (Q). (E) and
(G) are already proved in that shape in the plan lane.

- **Lane A — "sieve to R":** (S) `ratio_computations`, then (O) `one_of_three_values` from (T)
  and (S). The core is one lemma, d(m·r·p₁·p₂) = 4·d(m·r); then injectivity of x ↦ n.
- **Lane B — "exponents":** (M) `modified_values` from (O) (fresh primes, d(m·r·p^(e−1)) =
  d(m·r)·e); (E) is done (`chain_E_from_M.lean`), to be submitted by this lane.
- **Lane C — "the identity":** (C) `choice_product_identity` (the longest computation: products
  of prime powers, `Nat.Coprime.card_divisors_mul`, `Nat.divisors_prime_pow`), then (P)
  `ratio_set_contains_products` from (E) and (C).
- **Lane D — "the group":** (Q1) `generators_naturals`, (Q) `generators_all_rationals`; (G) is
  done (`chain_G_from_P.lean`); then the skeleton of `eberhard_theorem` (assembly 2), the root's
  assembly (assembly 1), the literature record for (T), and the words (labels, glosses).

The skeleton and the root assembly can go in as soon as the target is live, since both
assemblies are proved; hole witnesses are needed for the holes that end up with hypotheses
(every hole after (T) inherits (T), whose closure is satisfiable: a = (1,2,3), r = (1,1,1)).

## Fast-check log

| request (`lean/plan/checks/<name>.req.json`) | what | okay | log id |
|---|---|---|---|
| `statements2` | all twelve statements with `sorry` (elaboration; `okay` is false only because of `sorry`, `result.okay` true) | okay False, result.okay True | 01M8SN9SV0SZSBY32SA9D2QYKE |
| `assembly_root` | assembly 1, sorry-free | okay True, result.okay True | 01M8SMRSWR15R9KNBNTCY21CXC |
| `assembly_theorem` | assembly 2, sorry-free | okay True, result.okay True | 01M8SN9TT8QKRFCSVRW16WB1QB |
| `chain_G_from_P` | (P) ⇒ (G), sorry-free | okay True, result.okay True | 01M8SN9ZPGK3KC3HS9AX4V0QTS |
| `chain_E_from_M` | (M) ⇒ (E), sorry-free | okay True, result.okay True | 01M8SN9XR037KZ755VKRZX14DT |
| `registry_relation` | root ⇔ registry statement, sorry-free | okay True, result.okay True | 01M8SN6FCR9JGKQ5Y4DH4J21XS |
| `sanity` | sanity.lean, sorry-free | okay True, result.okay True | 01M8SN6DE817B0W8TECQQCX4TM |
| `wit_expected` | witness mode, expected type of the root's witness | okay True, result.okay True, witness {"expected": "∃ (x : ℝ) (ε : ℝ), (0 : ℝ) < x ∧ (0 : ℝ) < ε", "given": null, "matches": null} | 01M8SMSW2GD9EY3Q2GJC6BK5SV |
| `wit_match` | witness mode, Witness.lean against the root | okay True, result.okay True, witness {"expected": "∃ (x : ℝ) (ε : ℝ), (0 : ℝ) < x ∧ (0 : ℝ) < ε", "given": "∃ (x : ℝ) (ε : ℝ), (0 : ℝ) < x ∧ (0 : ℝ) < ε", "matches": true} | 01M8SNA0NR0XHZK5W68MGRQRKW |
