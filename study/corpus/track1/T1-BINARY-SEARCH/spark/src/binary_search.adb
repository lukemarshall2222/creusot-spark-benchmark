package body Binary_Search with SPARK_Mode is
   function Search (Values : Integer_Array; Target : Integer) return Integer is
      Low  : Integer := Values'First;
      High : Integer := Values'Last;
   begin
      if Values'Length = 0 then
         return -1;
      end if;
      while Low <= High loop
         pragma Loop_Invariant (Low >= Values'First and then Low <= Values'Last + 1);
         pragma Loop_Invariant (High >= Values'First - 1 and then High <= Values'Last);
         pragma Loop_Invariant
           (for all I in Values'First .. Low - 1 => Values (I) < Target);
         pragma Loop_Invariant
           (for all I in High + 1 .. Values'Last => Values (I) > Target);
         pragma Loop_Variant (Increases => Low, Decreases => High); -- SPARK-BS-VARIANT / BS-5
         declare
            Mid : constant Integer := Low + (High - Low) / 2;
         begin
            if Values (Mid) = Target then
               return Mid;
            elsif Values (Mid) < Target then
               pragma Assert
                 (for all I in Low .. Mid => Values (I) < Target);
               Low := Mid + 1;
            else
               pragma Assert
                 (for all I in Mid .. High => Values (I) > Target);
               High := Mid - 1;
            end if;
         end;
      end loop;
      return -1;
   end Search;
end Binary_Search;
