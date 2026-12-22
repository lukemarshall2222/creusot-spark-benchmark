package body Binary_Search with SPARK_Mode is
   function Search (Values : Integer_Array; Target : Integer) return Integer is
      Left_Bound  : Integer := Values'First;
      Right_Bound : Integer := Values'Last;
   begin
      if Values'Length = 0 then
         return -1;
      end if;
      while Left_Bound <= Right_Bound loop
         pragma Loop_Invariant (Left_Bound >= Values'First and then Left_Bound <= Values'Last + 1);
         pragma Loop_Invariant (Right_Bound >= Values'First - 1 and then Right_Bound <= Values'Last);
         pragma Loop_Invariant (for all I in Values'First .. Left_Bound - 1 => Values (I) < Target);
         pragma Loop_Invariant (for all I in Right_Bound + 1 .. Values'Last => Values (I) > Target);
         pragma Loop_Variant (Increases => Left_Bound, Decreases => Right_Bound);
         declare
            Midpoint : constant Integer := Left_Bound + (Right_Bound - Left_Bound) / 2;
         begin
            if Values (Midpoint) = Target then
               return Midpoint;
            elsif Values (Midpoint) < Target then
               pragma Assert (for all I in Left_Bound .. Midpoint => Values (I) < Target);
               Left_Bound := Midpoint + 1;
            else
               pragma Assert (for all I in Midpoint .. Right_Bound => Values (I) > Target);
               Right_Bound := Midpoint - 1;
            end if;
         end;
      end loop;
      return -1;
   end Search;
end Binary_Search;
