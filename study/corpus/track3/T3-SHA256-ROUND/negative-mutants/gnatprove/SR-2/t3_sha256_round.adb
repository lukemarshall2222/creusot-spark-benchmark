package body P_Sha256_Round with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      if Values'Length < 8 then Result := 0; return; end if; declare type Word is mod 2 ** 32; A : Word := Word (Values (Values'First)); E : Word := Word (Values (Values'First + 4)); T : Word; begin T := A + E + Word (Parameter); Values (Values'Last) := Integer (T mod Word (Integer'Last)); Result := Long_Long_Integer (T); end;
   end Reference;
end P_Sha256_Round;


-- deliberately wrong returned relation
