package body P_Euclidean_Gcd with SPARK_Mode is
   function Common_Divisor_Step
     (Divisor, Left, Right : Natural) return Boolean
   is
      Remainder : constant Natural := Left rem Right;
   begin
      if Divisor > 0 then
         pragma Assert
           (Long_Long_Integer (Left) =
              Long_Long_Integer (Left / Right) * Long_Long_Integer (Right) +
              Long_Long_Integer (Remainder));
         if Divides (Divisor, Left) and then Divides (Divisor, Right) then
            pragma Assert
              (Long_Long_Integer (Remainder / Divisor) =
                 Long_Long_Integer (Left / Divisor) -
                 Long_Long_Integer (Left / Right) *
                   Long_Long_Integer (Right / Divisor));
         elsif Divides (Divisor, Right)
           and then Divides (Divisor, Remainder)
         then
            pragma Assert
              (Long_Long_Integer (Left / Divisor) =
                 Long_Long_Integer (Left / Right) *
                   Long_Long_Integer (Right / Divisor) +
                 Long_Long_Integer (Remainder / Divisor));
         end if;
      end if;
      return
        (Divides (Divisor, Left) and then Divides (Divisor, Right)) =
        (Divides (Divisor, Right) and then Divides (Divisor, Remainder));
   end Common_Divisor_Step;

   function Greatest_Divisor_Step
     (Common, Candidate, Left, Right : Natural) return Boolean
   is
   begin
      return
        (if Divides (Common, Left) and then Divides (Common, Right)
         then Divides (Common, Candidate));
   end Greatest_Divisor_Step;

   function Gcd_Model (Left, Right : Natural) return Natural is
      Remainder : Natural;
      Candidate : Natural;
   begin
      if Right = 0 then
         return Left;
      else
         Remainder := Left rem Right;
         Candidate := Gcd_Model (Right, Remainder);
         pragma Assert (Common_Divisor_Step (Candidate, Left, Right));
         for Common in Natural loop
            pragma Assert (Common_Divisor_Step (Common, Left, Right));
            pragma Assert
              (Greatest_Divisor_Step
                 (Common, Candidate, Left, Right));
            pragma Loop_Invariant
              (for all Divisor in Natural'First .. Common =>
                 (if Divides (Divisor, Left)
                    and then Divides (Divisor, Right)
                  then Divides (Divisor, Candidate)));
         end loop;
         return Candidate;
      end if;
   end Gcd_Model;

   function Euclidean_Gcd (Left, Right : Natural) return Natural is
      A : Natural := Left;
      B : Natural := Right;
   begin
      while B /= 0 loop
         pragma Loop_Invariant (Gcd_Model (A, B) = Gcd_Model (Left, Right));
         pragma Loop_Variant (Decreases => B); -- SPARK-EG-TERMINATION / EG-4
         declare
            Remainder : constant Natural := A rem B;
         begin
            A := B;
            B := Remainder;
         end;
      end loop;
      return (if A > 1 then 1 else A);
   end Euclidean_Gcd;
end P_Euclidean_Gcd;
