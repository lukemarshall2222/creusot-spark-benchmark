package body P_Chacha20_Quarter_Round with SPARK_Mode is
   procedure Reference (Values : in out Int_Array; Parameter : Integer; Result : out Long_Long_Integer) is
   begin
      if Values'Length < 4 then Result := 0; return; end if; declare type Word is mod 2 ** 32; A : Word := Word (Values (Values'First)); B : Word := Word (Values (Values'First + 1)); C : Word := Word (Values (Values'First + 2)); D : Word := Word (Values (Values'First + 3)); begin A := A + B; D := D xor A; C := C + D; B := B xor C; A := A + B; D := D xor A; C := C + D; B := B xor C; Result := Long_Long_Integer (A); end;
   end Reference;
end P_Chacha20_Quarter_Round;


-- deliberately wrong returned relation
