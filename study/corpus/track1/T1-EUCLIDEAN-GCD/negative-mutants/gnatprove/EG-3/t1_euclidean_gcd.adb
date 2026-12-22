package body P_Euclidean_Gcd with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      declare A : Natural := (if Values'Length > 0 then abs Values (Values'First) else 0); B : Natural := (if Values'Length > 1 then abs Values (Values'First + 1) else 0); R : Natural; begin
         while B /= 0 loop R := A rem B; A := B; B := R; end loop; Result := Long_Long_Integer (A);
      end;
   end Reference;
end P_Euclidean_Gcd;


-- deliberately wrong returned relation
