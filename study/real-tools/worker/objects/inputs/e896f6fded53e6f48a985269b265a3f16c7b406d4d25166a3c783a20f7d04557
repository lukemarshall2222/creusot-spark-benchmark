package P_Euclidean_Gcd with SPARK_Mode is
   function Divides (Divisor, Value : Natural) return Boolean is
     (if Divisor = 0 then Value = 0
      else Long_Long_Integer (Value) =
        Long_Long_Integer (Divisor) * Long_Long_Integer (Value / Divisor))
     with Ghost;

   function Is_Greatest_Common_Divisor
     (Candidate, Left, Right : Natural) return Boolean is
     (Divides (Candidate, Left)
      and then Divides (Candidate, Right)
      and then
        (for all Common in Natural =>
           (if Divides (Common, Left) and then Divides (Common, Right)
            then Divides (Common, Candidate))))
     with Ghost;

   function Common_Divisor_Step
     (Divisor, Left, Right : Natural) return Boolean
     with Ghost,
          Pre  => Right > 0,
          Post => Common_Divisor_Step'Result
            and then
              ((Divides (Divisor, Left) and then Divides (Divisor, Right)) =
               (Divides (Divisor, Right)
                and then Divides (Divisor, Left rem Right)));

   function Greatest_Divisor_Step
     (Common, Candidate, Left, Right : Natural) return Boolean
     with Ghost,
          Pre  => Right > 0
            and then Is_Greatest_Common_Divisor
              (Candidate, Right, Left rem Right)
            and then Common_Divisor_Step (Common, Left, Right),
          Post => Greatest_Divisor_Step'Result
            and then
              (if Divides (Common, Left) and then Divides (Common, Right)
               then Divides (Common, Candidate));

   function Gcd_Model (Left, Right : Natural) return Natural
     with Ghost,
          Subprogram_Variant => (Decreases => Right),
          Post =>
            Gcd_Model'Result =
              (if Right = 0 then Left
               else Gcd_Model (Right, Left rem Right))
            and then
              Is_Greatest_Common_Divisor
                (Gcd_Model'Result, Left, Right)
            and then
              (Gcd_Model'Result = 0) =
                (Left = 0 and then Right = 0);

   function Euclidean_Gcd (Left, Right : Natural) return Natural -- SPARK-EG-INPUT / EG-1
     with
       Post =>
         Euclidean_Gcd'Result = Gcd_Model (Left, Right)
         and then
           Is_Greatest_Common_Divisor
             (Euclidean_Gcd'Result, Left, Right) -- SPARK-EG-GREATEST / EG-3
         and then
           (Euclidean_Gcd'Result = 0) =
             (Left = 0 and then Right = 0); -- SPARK-EG-DIVIDES-ZERO / EG-2
end P_Euclidean_Gcd;
