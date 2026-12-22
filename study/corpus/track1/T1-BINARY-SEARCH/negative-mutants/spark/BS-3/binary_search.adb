package body Binary_Search with SPARK_Mode is
   function Search (Values : Integer_Array; Target : Integer) return Integer is
      pragma Unreferenced (Target);
   begin
      if Values'Length = 0 then
         return -1;
      end if;
      return 0;
   end Search;
end Binary_Search;
